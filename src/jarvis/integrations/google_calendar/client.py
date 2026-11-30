"""Google Calendar OAuth2 client and in-memory test provider."""

from __future__ import annotations

import asyncio
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar"]


def resolve_zone(tz_name: str) -> tzinfo:
    """Resolve an IANA timezone name, falling back cleanly to UTC."""
    if not tz_name or tz_name.upper() == "UTC":
        return UTC
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return UTC


def ensure_rfc3339(value: str, timezone_name: str = "UTC") -> str:
    """Ensure an ISO timestamp includes an explicit UTC/offset suffix for Google Calendar."""
    cleaned = value.strip()
    dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=resolve_zone(timezone_name))
    return dt.isoformat()


@dataclass(slots=True)
class CalendarEvent:
    """Normalized calendar event shared across providers, tools, and briefings."""

    id: str
    summary: str
    start: str
    end: str
    location: str = ""
    description: str = ""
    html_link: str = ""
    all_day: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CalendarProvider(Protocol):
    """Protocol implemented by GoogleCalendarClient and test doubles."""

    def is_connected(self) -> bool:
        ...

    def status_summary(self) -> dict[str, Any]:
        ...

    async def list_events(self, start_iso: str, end_iso: str) -> list[CalendarEvent]:
        ...

    async def create_event(
        self,
        *,
        summary: str,
        start_iso: str,
        end_iso: str,
        description: str = "",
        location: str = "",
        timezone_name: str = "UTC",
    ) -> CalendarEvent:
        ...

    async def update_event(
        self,
        event_id: str,
        *,
        summary: str | None = None,
        start_iso: str | None = None,
        end_iso: str | None = None,
        description: str | None = None,
        location: str | None = None,
        timezone_name: str = "UTC",
    ) -> CalendarEvent:
        ...

    async def delete_event(self, event_id: str) -> dict[str, Any]:
        ...


class GoogleCalendarClient:
    """Async wrapper over Google Calendar v3 API with Desktop OAuth2 persistence."""

    def __init__(
        self,
        *,
        credentials_path: Path | str,
        token_path: Path | str,
        calendar_id: str = "primary",
        timezone_name: str = "UTC",
        service_factory: Any = None,
    ) -> None:
        self.credentials_path = Path(credentials_path)
        self.token_path = Path(token_path)
        self.calendar_id = calendar_id
        self.timezone_name = timezone_name
        self._service_factory = service_factory
        self._pending_oauth_server: HTTPServer | None = None

    def _load_credentials(self) -> Credentials | None:
        if not self.token_path.exists():
            return None
        creds = Credentials.from_authorized_user_file(str(self.token_path), CALENDAR_SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            self.token_path.parent.mkdir(parents=True, exist_ok=True)
            self.token_path.write_text(creds.to_json(), encoding="utf-8")
        return creds if creds and creds.valid else None

    def is_connected(self) -> bool:
        if self._service_factory is not None:
            return True
        return self.token_path.exists()

    def status_summary(self) -> dict[str, Any]:
        return {
            "provider": "google_calendar",
            "has_credentials_file": self.credentials_path.exists(),
            "has_token_file": self.token_path.exists(),
            "connected": self.is_connected(),
            "credentials_path": str(self.credentials_path),
            "token_path": str(self.token_path),
        }

    async def authenticate_interactive(self) -> dict[str, Any]:
        """Launch local OAuth2 browser consent flow and store refreshed token.json."""
        if not self.credentials_path.exists():
            raise FileNotFoundError(
                f"Google OAuth credentials file not found at {self.credentials_path}. "
                "Download Desktop App credentials JSON from Google Cloud Console first."
            )

        def _run_flow() -> None:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(self.credentials_path),
                CALENDAR_SCOPES,
            )
            creds = flow.run_local_server(port=0)
            self.token_path.parent.mkdir(parents=True, exist_ok=True)
            self.token_path.write_text(creds.to_json(), encoding="utf-8")

        await asyncio.to_thread(_run_flow)
        return self.status_summary()

    def start_browser_auth(self) -> str:
        """Start a local OAuth2 callback listener and return the Google consent URL immediately."""
        if not self.credentials_path.exists():
            raise FileNotFoundError(
                f"Google OAuth credentials file not found at {self.credentials_path}. "
                "Download Desktop App credentials JSON from Google Cloud Console first."
            )

        if self._pending_oauth_server is not None:
            try:
                self._pending_oauth_server.server_close()
            except Exception:
                pass
            self._pending_oauth_server = None

        flow = InstalledAppFlow.from_client_secrets_file(
            str(self.credentials_path),
            CALENDAR_SCOPES,
        )
        token_path = self.token_path
        done_event = threading.Event()
        parent = self

        class _OAuthCallbackHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)
                if "code" not in qs and "error" not in qs:
                    self.send_response(404)
                    self.end_headers()
                    return

                if "error" in qs:
                    err = qs["error"][0]
                    self.send_response(400)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(
                        f"<h3>Google Calendar authorization failed: {err}</h3>"
                        "<p>You can close this tab and retry in Jarvis Setup.</p>".encode()
                    )
                    done_event.set()
                    return

                code = qs["code"][0]
                try:
                    flow.fetch_token(code=code)
                    creds = flow.credentials
                    token_path.parent.mkdir(parents=True, exist_ok=True)
                    token_path.write_text(creds.to_json(), encoding="utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(
                        b"<h2>Jarvis: Google Calendar Connected!</h2>"
                        b"<p>You may close this tab and return to Jarvis.</p>"
                    )
                except Exception as exc:
                    self.send_response(500)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(
                        f"<h3>Failed to exchange OAuth code: {exc}</h3>".encode()
                    )
                finally:
                    done_event.set()

        server = HTTPServer(("localhost", 0), _OAuthCallbackHandler)
        server.timeout = 300
        port = server.server_address[1]
        flow.redirect_uri = f"http://localhost:{port}/"
        auth_url, _ = flow.authorization_url(
            access_type="offline",
            prompt="consent",
        )
        self._pending_oauth_server = server

        def _serve_callback() -> None:
            try:
                for _ in range(8):
                    if done_event.is_set():
                        break
                    server.handle_request()
            finally:
                try:
                    server.server_close()
                except Exception:
                    pass
                if parent._pending_oauth_server is server:
                    parent._pending_oauth_server = None

        threading.Thread(target=_serve_callback, daemon=True).start()
        return auth_url

    def _get_service(self) -> Any:
        if self._service_factory is not None:
            return self._service_factory()
        creds = self._load_credentials()
        if creds is None:
            raise RuntimeError(
                "Google Calendar is not authenticated yet. Connect it in the Setup Wizard first."
            )
        return build("calendar", "v3", credentials=creds, cache_discovery=False)

    @staticmethod
    def _parse_api_event(raw: dict[str, Any]) -> CalendarEvent:
        start_obj = raw.get("start", {})
        end_obj = raw.get("end", {})
        all_day = "date" in start_obj and "dateTime" not in start_obj
        return CalendarEvent(
            id=str(raw.get("id", "")),
            summary=str(raw.get("summary") or "(Untitled event)"),
            start=str(start_obj.get("dateTime") or start_obj.get("date") or ""),
            end=str(end_obj.get("dateTime") or end_obj.get("date") or ""),
            location=str(raw.get("location") or ""),
            description=str(raw.get("description") or ""),
            html_link=str(raw.get("htmlLink") or ""),
            all_day=all_day,
        )

    async def list_events(self, start_iso: str, end_iso: str) -> list[CalendarEvent]:
        time_min = ensure_rfc3339(start_iso, self.timezone_name)
        time_max = ensure_rfc3339(end_iso, self.timezone_name)

        def _call() -> list[CalendarEvent]:
            svc = self._get_service()
            resp = (
                svc.events()
                .list(
                    calendarId=self.calendar_id,
                    timeMin=time_min,
                    timeMax=time_max,
                    singleEvents=True,
                    orderBy="startTime",
                )
                .execute()
            )
            return [self._parse_api_event(item) for item in resp.get("items", [])]

        return await asyncio.to_thread(_call)

    async def create_event(
        self,
        *,
        summary: str,
        start_iso: str,
        end_iso: str,
        description: str = "",
        location: str = "",
        timezone_name: str = "UTC",
    ) -> CalendarEvent:
        tz = timezone_name or self.timezone_name
        body: dict[str, Any] = {
            "summary": summary,
            "start": {"dateTime": ensure_rfc3339(start_iso, tz), "timeZone": tz},
            "end": {"dateTime": ensure_rfc3339(end_iso, tz), "timeZone": tz},
        }
        if description:
            body["description"] = description
        if location:
            body["location"] = location

        def _call() -> CalendarEvent:
            svc = self._get_service()
            created = svc.events().insert(calendarId=self.calendar_id, body=body).execute()
            return self._parse_api_event(created)

        return await asyncio.to_thread(_call)

    async def update_event(
        self,
        event_id: str,
        *,
        summary: str | None = None,
        start_iso: str | None = None,
        end_iso: str | None = None,
        description: str | None = None,
        location: str | None = None,
        timezone_name: str = "UTC",
    ) -> CalendarEvent:
        tz = timezone_name or self.timezone_name

        def _call() -> CalendarEvent:
            svc = self._get_service()
            patch: dict[str, Any] = {}
            if summary is not None:
                patch["summary"] = summary
            if description is not None:
                patch["description"] = description
            if location is not None:
                patch["location"] = location
            if start_iso is not None:
                patch["start"] = {"dateTime": ensure_rfc3339(start_iso, tz), "timeZone": tz}
            if end_iso is not None:
                patch["end"] = {"dateTime": ensure_rfc3339(end_iso, tz), "timeZone": tz}
            updated = (
                svc.events()
                .patch(calendarId=self.calendar_id, eventId=event_id, body=patch)
                .execute()
            )
            return self._parse_api_event(updated)

        return await asyncio.to_thread(_call)

    async def delete_event(self, event_id: str) -> dict[str, Any]:
        def _call() -> dict[str, Any]:
            svc = self._get_service()
            svc.events().delete(calendarId=self.calendar_id, eventId=event_id).execute()
            return {"deleted": True, "event_id": event_id}

        return await asyncio.to_thread(_call)


class InMemoryCalendarClient:
    """In-memory CalendarProvider for tests and sandboxed previews."""

    def __init__(
        self,
        initial_events: list[CalendarEvent] | None = None,
        *,
        connected: bool = True,
        timezone_name: str = "UTC",
    ) -> None:
        self._events: dict[str, CalendarEvent] = {e.id: e for e in (initial_events or [])}
        self._connected = connected
        self.timezone_name = timezone_name

    def is_connected(self) -> bool:
        return self._connected

    def status_summary(self) -> dict[str, Any]:
        return {
            "provider": "in_memory",
            "has_credentials_file": self._connected,
            "has_token_file": self._connected,
            "connected": self._connected,
        }

    async def list_events(self, start_iso: str, end_iso: str) -> list[CalendarEvent]:
        start_dt = datetime.fromisoformat(ensure_rfc3339(start_iso, self.timezone_name))
        end_dt = datetime.fromisoformat(ensure_rfc3339(end_iso, self.timezone_name))
        matched: list[CalendarEvent] = []
        for ev in self._events.values():
            ev_start = datetime.fromisoformat(ensure_rfc3339(ev.start, self.timezone_name))
            ev_end = datetime.fromisoformat(ensure_rfc3339(ev.end, self.timezone_name))
            if ev_end > start_dt and ev_start < end_dt:
                matched.append(ev)
        matched.sort(key=lambda e: e.start)
        return matched

    async def create_event(
        self,
        *,
        summary: str,
        start_iso: str,
        end_iso: str,
        description: str = "",
        location: str = "",
        timezone_name: str = "UTC",
    ) -> CalendarEvent:
        tz = timezone_name or self.timezone_name
        ev = CalendarEvent(
            id=str(uuid.uuid4())[:8],
            summary=summary,
            start=ensure_rfc3339(start_iso, tz),
            end=ensure_rfc3339(end_iso, tz),
            location=location,
            description=description,
        )
        self._events[ev.id] = ev
        return ev

    async def update_event(
        self,
        event_id: str,
        *,
        summary: str | None = None,
        start_iso: str | None = None,
        end_iso: str | None = None,
        description: str | None = None,
        location: str | None = None,
        timezone_name: str = "UTC",
    ) -> CalendarEvent:
        if event_id not in self._events:
            raise KeyError(f"Calendar event '{event_id}' not found.")
        tz = timezone_name or self.timezone_name
        ev = self._events[event_id]
        updated = CalendarEvent(
            id=ev.id,
            summary=summary if summary is not None else ev.summary,
            start=ensure_rfc3339(start_iso, tz) if start_iso is not None else ev.start,
            end=ensure_rfc3339(end_iso, tz) if end_iso is not None else ev.end,
            location=location if location is not None else ev.location,
            description=description if description is not None else ev.description,
            html_link=ev.html_link,
            all_day=ev.all_day,
        )
        self._events[event_id] = updated
        return updated

    async def delete_event(self, event_id: str) -> dict[str, Any]:
        if event_id not in self._events:
            raise KeyError(f"Calendar event '{event_id}' not found.")
        removed = self._events.pop(event_id)
        return {"deleted": True, "event_id": event_id, "summary": removed.summary}


def find_schedule_conflicts(
    events: list[CalendarEvent],
    timezone_name: str = "UTC",
) -> list[dict[str, Any]]:
    """Detect overlapping timed events within a chronologically ordered list."""
    timed = [e for e in events if not e.all_day]
    parsed = sorted(
        [
            (
                datetime.fromisoformat(ensure_rfc3339(e.start, timezone_name)),
                datetime.fromisoformat(ensure_rfc3339(e.end, timezone_name)),
                e,
            )
            for e in timed
        ],
        key=lambda item: item[0],
    )
    conflicts: list[dict[str, Any]] = []
    for idx in range(len(parsed) - 1):
        s1, e1, ev1 = parsed[idx]
        s2, _e2, ev2 = parsed[idx + 1]
        if s2 < e1:
            conflicts.append(
                {
                    "first": ev1.summary,
                    "second": ev2.summary,
                    "overlap_start": s2.isoformat(),
                    "overlap_end": min(e1, _e2).isoformat(),
                }
            )
    return conflicts


def compute_free_slots(
    events: list[CalendarEvent],
    *,
    day_date: str,
    duration_minutes: int = 30,
    work_start_hour: int = 8,
    work_end_hour: int = 20,
    timezone_name: str = "UTC",
) -> list[dict[str, str]]:
    """Return available contiguous time blocks >= duration_minutes on a given YYYY-MM-DD."""
    tz = resolve_zone(timezone_name)
    base_day = datetime.fromisoformat(f"{day_date}T00:00:00").replace(tzinfo=tz)
    window_start = base_day.replace(hour=work_start_hour, minute=0, second=0)
    window_end = base_day.replace(hour=work_end_hour, minute=0, second=0)
    min_delta = timedelta(minutes=duration_minutes)

    busy: list[tuple[datetime, datetime]] = []
    for ev in events:
        if ev.all_day:
            continue
        ev_start = datetime.fromisoformat(ensure_rfc3339(ev.start, timezone_name)).astimezone(tz)
        ev_end = datetime.fromisoformat(ensure_rfc3339(ev.end, timezone_name)).astimezone(tz)
        clamped_start = max(ev_start, window_start)
        clamped_end = min(ev_end, window_end)
        if clamped_start < clamped_end:
            busy.append((clamped_start, clamped_end))
    busy.sort(key=lambda b: b[0])

    slots: list[dict[str, str]] = []
    cursor = window_start
    for b_start, b_end in busy:
        if b_start - cursor >= min_delta:
            slots.append({"start": cursor.isoformat(), "end": b_start.isoformat()})
        cursor = max(cursor, b_end)

    if window_end - cursor >= min_delta:
        slots.append({"start": cursor.isoformat(), "end": window_end.isoformat()})
    return slots
