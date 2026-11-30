"""Tests for daily briefing weather, RSS/Atom parsing, caching, and tool execution."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from jarvis.config import Settings
from jarvis.core.briefing_service import BriefingService, parse_feed_xml
from jarvis.core.memory import MemoryStore
from jarvis.integrations.google_calendar.client import CalendarEvent, InMemoryCalendarClient
from jarvis.tools.briefing_tools import register_briefing_tools
from jarvis.tools.registry import ToolRegistry

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Tech Digest</title>
    <item>
      <title>Local AI Routers Hit Sub-300ms Latency</title>
      <link>https://example.com/1</link>
    </item>
  </channel>
</rss>
"""

SAMPLE_ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Engineering Notes</title>
  <entry>
    <title>Designing Barge-In Voice Pipelines</title>
    <link href="https://example.com/atom-1" />
  </entry>
</feed>
"""


def test_parse_rss_and_atom_feeds() -> None:
    rss_items = parse_feed_xml(SAMPLE_RSS, "https://example.com/rss")
    assert len(rss_items) == 1
    assert rss_items[0]["source"] == "Tech Digest"
    assert "Sub-300ms" in rss_items[0]["title"]

    atom_items = parse_feed_xml(SAMPLE_ATOM, "https://example.com/atom")
    assert len(atom_items) == 1
    assert atom_items[0]["source"] == "Engineering Notes"
    assert atom_items[0]["link"] == "https://example.com/atom-1"


@pytest.mark.asyncio
async def test_briefing_service_aggregates_and_caches(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "geocoding-api.open-meteo.com" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Tehran",
                            "country": "Iran",
                            "latitude": 35.7,
                            "longitude": 51.4,
                        }
                    ]
                },
            )
        if "api.open-meteo.com" in url:
            return httpx.Response(
                200,
                json={
                    "current": {
                        "temperature_2m": 18.5,
                        "apparent_temperature": 17.2,
                        "weather_code": 1,
                    },
                    "daily": {
                        "temperature_2m_max": [21.0],
                        "temperature_2m_min": [11.0],
                        "precipitation_probability_max": [10],
                    },
                },
            )
        return httpx.Response(200, text=SAMPLE_RSS)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        today = datetime.now(UTC).date().isoformat()
        cal = InMemoryCalendarClient(
            [
                CalendarEvent(
                    id="m1",
                    summary="Systems Design Sync",
                    start=f"{today}T10:00:00+00:00",
                    end=f"{today}T11:00:00+00:00",
                )
            ]
        )
        memory = MemoryStore(tmp_path / "jarvis.db")
        memory.save_idea("Voice Agent Cache", "Pre-warm WebSocket before VAD commit")
        settings = Settings(
            jarvis_data_dir=tmp_path,
            jarvis_location="Tehran",
            jarvis_rss_feeds="https://example.com/rss",
            jarvis_user_name="Sina",
        )
        service = BriefingService(
            settings=settings,
            memory=memory,
            calendar=cal,
            http_client=http_client,
        )

        registry = ToolRegistry()
        register_briefing_tools(registry, service)
        res = await registry.execute("generate_daily_briefing", {"force_refresh": True})
        assert res.status == "ok"
        briefing = json.loads(res.output)

        assert briefing["payload"]["weather"]["temperature_c"] == 18.5
        assert len(briefing["payload"]["calendar"]["today"]) == 1
        assert len(briefing["payload"]["ideas"]) == 1
        assert len(briefing["payload"]["headlines"]) == 1
        assert "Systems Design Sync" in briefing["summary_text"]
        assert "Sina" in briefing["summary_text"]

        # Subsequent call without force_refresh hits SQLite cache
        cached = await service.generate_daily_briefing(force_refresh=False)
        assert cached["briefing_date"] == today
        memory.close()
