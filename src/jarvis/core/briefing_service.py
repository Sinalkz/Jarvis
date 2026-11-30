"""Daily briefing aggregator combining calendar, ideas, weather, and RSS feeds."""

from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from typing import Any

import httpx

from jarvis.config import Settings
from jarvis.core.memory import MemoryStore
from jarvis.integrations.google_calendar.client import (
    CalendarProvider,
    find_schedule_conflicts,
    resolve_zone,
)

WMO_WEATHER_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Light rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Light snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Rain showers",
    95: "Thunderstorm",
}


def _strip_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_feed_xml(xml_text: str, source_url: str, max_items: int = 3) -> list[dict[str, str]]:
    """Parse RSS 2.0 or Atom XML into normalized headline dictionaries."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    items: list[dict[str, str]] = []
    root_name = _strip_tag(root.tag).lower()

    if root_name == "rss" or root.find("channel") is not None:
        channel = root.find("channel")
        source_title = (channel.findtext("title") if channel is not None else "") or source_url
        nodes = channel.findall("item") if channel is not None else []
        for node in nodes[:max_items]:
            title = (node.findtext("title") or "").strip()
            link = (node.findtext("link") or "").strip()
            pub = (node.findtext("pubDate") or "").strip()
            if title:
                items.append(
                    {
                        "title": title,
                        "link": link,
                        "source": source_title.strip(),
                        "published": pub,
                    }
                )
        return items

    # Atom fallback
    source_title = source_url
    entries: list[ET.Element] = []
    for child in root:
        name = _strip_tag(child.tag).lower()
        if name == "title" and child.text:
            source_title = child.text.strip()
        elif name == "entry":
            entries.append(child)

    for entry in entries[:max_items]:
        title = ""
        link = ""
        published = ""
        for field in entry:
            fname = _strip_tag(field.tag).lower()
            if fname == "title" and field.text:
                title = field.text.strip()
            elif fname == "link" and not link:
                link = (field.attrib.get("href") or field.text or "").strip()
            elif fname in ("updated", "published") and field.text:
                published = field.text.strip()
        if title:
            items.append(
                {
                    "title": title,
                    "link": link,
                    "source": source_title,
                    "published": published,
                }
            )
    return items


async def fetch_weather(
    location: str,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Fetch current weather and daily range via Open-Meteo (no API key required)."""
    cleaned = location.strip()
    if not cleaned:
        return {"available": False, "reason": "No location configured"}

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=8.0)
    try:
        geo_resp = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": cleaned, "count": 1, "language": "en", "format": "json"},
        )
        geo_resp.raise_for_status()
        geo_data = geo_resp.json()
        results = geo_data.get("results") or []
        if not results:
            return {"available": False, "location": cleaned, "reason": "Location not found"}

        top = results[0]
        fc_resp = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": top["latitude"],
                "longitude": top["longitude"],
                "current": "temperature_2m,apparent_temperature,weather_code",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": 1,
            },
        )
        fc_resp.raise_for_status()
        fc = fc_resp.json()
        current = fc.get("current", {})
        daily = fc.get("daily", {})
        code = int(current.get("weather_code", 0))
        return {
            "available": True,
            "location": f"{top.get('name', cleaned)}, {top.get('country', '')}".strip(", "),
            "temperature_c": current.get("temperature_2m"),
            "feels_like_c": current.get("apparent_temperature"),
            "condition": WMO_WEATHER_CODES.get(code, "Clear"),
            "high_c": (daily.get("temperature_2m_max") or [None])[0],
            "low_c": (daily.get("temperature_2m_min") or [None])[0],
            "precip_chance": (daily.get("precipitation_probability_max") or [None])[0],
        }
    except Exception as exc:
        return {"available": False, "location": cleaned, "reason": str(exc)}
    finally:
        if owns_client:
            await client.aclose()


async def fetch_feeds(
    feed_urls: list[str],
    *,
    http_client: httpx.AsyncClient | None = None,
    per_feed: int = 3,
) -> list[dict[str, str]]:
    """Concurrently fetch and parse configured RSS/Atom topic feeds."""
    if not feed_urls:
        return []

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=8.0, follow_redirects=True)

    async def _one(url: str) -> list[dict[str, str]]:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            return parse_feed_xml(resp.text, url, max_items=per_feed)
        except Exception:
            return []

    try:
        batches = await asyncio.gather(*(_one(u) for u in feed_urls[:6]))
        return [item for batch in batches for item in batch]
    finally:
        if owns_client:
            await client.aclose()


class BriefingService:
    """Builds and caches structured + spoken daily briefings."""

    def __init__(
        self,
        *,
        settings: Settings,
        memory: MemoryStore,
        calendar: CalendarProvider,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.memory = memory
        self.calendar = calendar
        self._http_client = http_client

    async def _fetch_calendar_block(self, now: datetime) -> dict[str, Any]:
        if not self.calendar.is_connected():
            return {"connected": False, "today": [], "tomorrow": [], "conflicts": []}

        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        tomorrow_start = today_start + timedelta(days=1)
        window_end = today_start + timedelta(days=2)
        try:
            events = await self.calendar.list_events(
                today_start.isoformat(),
                window_end.isoformat(),
            )
            today_date = today_start.date().isoformat()
            tomorrow_date = tomorrow_start.date().isoformat()
            today_events = [e for e in events if e.start[:10] == today_date]
            tomorrow_events = [e for e in events if e.start[:10] == tomorrow_date]
            conflicts = find_schedule_conflicts(today_events, self.settings.jarvis_timezone)
            return {
                "connected": True,
                "today": [e.to_dict() for e in today_events],
                "tomorrow": [e.to_dict() for e in tomorrow_events],
                "conflicts": conflicts,
            }
        except Exception as exc:
            return {
                "connected": False,
                "error": str(exc),
                "today": [],
                "tomorrow": [],
                "conflicts": [],
            }

    def _compose_spoken_summary(self, payload: dict[str, Any]) -> str:
        user_name = self.settings.jarvis_user_name
        parts: list[str] = [f"Good day, {user_name}. Here is your briefing for {payload['date']}."]

        weather = payload["weather"]
        if weather.get("available"):
            parts.append(
                f"In {weather['location']}, it's currently {weather['temperature_c']} degrees "
                f"Celsius with {weather['condition'].lower()}, reaching a high of "
                f"{weather['high_c']}."
            )

        cal = payload["calendar"]
        if cal.get("connected"):
            today_count = len(cal.get("today", []))
            if today_count == 0:
                parts.append("Your calendar is completely clear today.")
            else:
                first = cal["today"][0]
                parts.append(
                    f"You have {today_count} event{'s' if today_count != 1 else ''} today, "
                    f"starting with {first['summary']}."
                )
            if cal.get("conflicts"):
                parts.append(
                    f"Heads up: there are {len(cal['conflicts'])} overlapping schedule conflicts."
                )
        else:
            parts.append("Google Calendar isn't connected yet.")

        ideas = payload["ideas"]
        if ideas:
            parts.append(
                f"You have {len(ideas)} open idea thread{'s' if len(ideas) != 1 else ''} "
                f"in memory, most recently {ideas[0]['title']}."
            )

        headlines = payload["headlines"]
        if headlines:
            parts.append(f"Top headline on your feeds: {headlines[0]['title']}.")

        return " ".join(parts)

    async def generate_daily_briefing(self, *, force_refresh: bool = False) -> dict[str, Any]:
        """Generate or return today's cached briefing payload + spoken summary."""
        tz = resolve_zone(self.settings.jarvis_timezone)
        now = datetime.now(tz)
        today_key = now.date().isoformat()

        if not force_refresh:
            cached = self.memory.get_briefing(today_key)
            if cached is not None:
                return cached

        cal_block, weather_block, headlines = await asyncio.gather(
            self._fetch_calendar_block(now),
            fetch_weather(self.settings.jarvis_location, http_client=self._http_client),
            fetch_feeds(self.settings.rss_feed_list, http_client=self._http_client),
        )
        ideas = self.memory.list_ideas(status="exploring", limit=5)

        payload: dict[str, Any] = {
            "date": today_key,
            "generated_at": now.isoformat(),
            "user_name": self.settings.jarvis_user_name,
            "calendar": cal_block,
            "weather": weather_block,
            "ideas": ideas,
            "headlines": headlines,
        }
        summary_text = self._compose_spoken_summary(payload)
        return self.memory.save_briefing(today_key, payload, summary_text)
