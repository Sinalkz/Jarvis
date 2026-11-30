"""Google Calendar tools registered with confirmation gates on edits and deletions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from jarvis.integrations.google_calendar.client import (
    CalendarProvider,
    compute_free_slots,
    find_schedule_conflicts,
    resolve_zone,
)
from jarvis.tools.registry import RiskTier, ToolRegistry, ToolSpec


def register_calendar_tools(
    registry: ToolRegistry,
    calendar: CalendarProvider,
    default_timezone: str = "UTC",
) -> None:
    """Register read, slot-finding, create, update, and delete Calendar tools."""

    async def list_calendar_events(args: dict[str, Any]) -> dict[str, Any]:
        if not calendar.is_connected():
            return {
                "connected": False,
                "events": [],
                "message": "Google Calendar is not connected yet. Open Setup Wizard to authorize.",
            }
        tz = resolve_zone(default_timezone)
        now = datetime.now(tz)
        days = int(args.get("days", 1))
        day_start = now.replace(hour=0, minute=0, second=0)
        start_iso = str(args.get("start_iso") or day_start.isoformat())
        end_iso = str(
            args.get("end_iso") or (day_start + timedelta(days=max(1, days))).isoformat()
        )
        events = await calendar.list_events(start_iso, end_iso)
        conflicts = find_schedule_conflicts(events, default_timezone)
        return {
            "connected": True,
            "events": [e.to_dict() for e in events],
            "conflicts": conflicts,
            "count": len(events),
        }

    async def find_free_slots_tool(args: dict[str, Any]) -> dict[str, Any]:
        if not calendar.is_connected():
            return {"connected": False, "slots": []}
        tz = resolve_zone(default_timezone)
        day_date = str(args.get("date") or datetime.now(tz).date().isoformat())
        duration = int(args.get("duration_minutes", 30))
        start_iso = f"{day_date}T00:00:00"
        end_iso = f"{day_date}T23:59:59"
        events = await calendar.list_events(start_iso, end_iso)
        slots = compute_free_slots(
            events,
            day_date=day_date,
            duration_minutes=duration,
            timezone_name=default_timezone,
        )
        return {"date": day_date, "duration_minutes": duration, "free_slots": slots}

    async def create_calendar_event(args: dict[str, Any]) -> dict[str, Any]:
        if not calendar.is_connected():
            return {"error": "Google Calendar is not connected yet."}
        ev = await calendar.create_event(
            summary=str(args["summary"]),
            start_iso=str(args["start_iso"]),
            end_iso=str(args["end_iso"]),
            description=str(args.get("description", "")),
            location=str(args.get("location", "")),
            timezone_name=str(args.get("timezone") or default_timezone),
        )
        return {"created": True, "event": ev.to_dict()}

    async def update_calendar_event(args: dict[str, Any]) -> dict[str, Any]:
        if not calendar.is_connected():
            return {"error": "Google Calendar is not connected yet."}
        ev = await calendar.update_event(
            str(args["event_id"]),
            summary=args.get("summary"),
            start_iso=args.get("start_iso"),
            end_iso=args.get("end_iso"),
            description=args.get("description"),
            location=args.get("location"),
            timezone_name=str(args.get("timezone") or default_timezone),
        )
        return {"updated": True, "event": ev.to_dict()}

    async def delete_calendar_event(args: dict[str, Any]) -> dict[str, Any]:
        if not calendar.is_connected():
            return {"error": "Google Calendar is not connected yet."}
        return await calendar.delete_event(str(args["event_id"]))

    registry.register(
        ToolSpec(
            name="list_calendar_events",
            description="List Google Calendar events and detect scheduling conflicts.",
            parameters={
                "type": "object",
                "properties": {
                    "start_iso": {"type": "string", "description": "Optional ISO start timestamp."},
                    "end_iso": {"type": "string", "description": "Optional ISO end timestamp."},
                    "days": {"type": "integer", "default": 1},
                },
            },
            handler=list_calendar_events,
            risk_tier=RiskTier.READ_ONLY,
        )
    )

    registry.register(
        ToolSpec(
            name="find_free_slots",
            description="Find open time blocks on a given date (YYYY-MM-DD).",
            parameters={
                "type": "object",
                "properties": {
                    "date": {
                        "type": "string",
                        "description": f"Date YYYY-MM-DD (today UTC: {datetime.now(UTC).date()})",
                    },
                    "duration_minutes": {"type": "integer", "default": 30},
                },
            },
            handler=find_free_slots_tool,
            risk_tier=RiskTier.READ_ONLY,
        )
    )

    registry.register(
        ToolSpec(
            name="create_calendar_event",
            description="Create a new Google Calendar event.",
            parameters={
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                    "start_iso": {"type": "string", "description": "ISO start datetime."},
                    "end_iso": {"type": "string", "description": "ISO end datetime."},
                    "description": {"type": "string"},
                    "location": {"type": "string"},
                },
                "required": ["summary", "start_iso", "end_iso"],
            },
            handler=create_calendar_event,
            risk_tier=RiskTier.MUTATING,
            requires_confirmation=False,
        )
    )

    registry.register(
        ToolSpec(
            name="update_calendar_event",
            description=(
                "Reschedule or modify an existing Google Calendar event (needs confirmation)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "event_id": {"type": "string"},
                    "summary": {"type": "string"},
                    "start_iso": {"type": "string"},
                    "end_iso": {"type": "string"},
                    "description": {"type": "string"},
                    "location": {"type": "string"},
                },
                "required": ["event_id"],
            },
            handler=update_calendar_event,
            risk_tier=RiskTier.MUTATING,
            requires_confirmation=True,
            describe_action=lambda a: (
                f"Update calendar event '{a.get('event_id')}'"
                + (f" to '{a['summary']}'" if a.get("summary") else "")
                + (f" at {a['start_iso']}" if a.get("start_iso") else "")
            ),
        )
    )

    registry.register(
        ToolSpec(
            name="delete_calendar_event",
            description="Delete an existing Google Calendar event (needs confirmation).",
            parameters={
                "type": "object",
                "properties": {
                    "event_id": {"type": "string"},
                    "summary": {
                        "type": "string",
                        "description": "Optional title for confirmation.",
                    },
                },
                "required": ["event_id"],
            },
            handler=delete_calendar_event,
            risk_tier=RiskTier.MUTATING,
            requires_confirmation=True,
            describe_action=lambda a: (
                f"Delete calendar event '{a.get('summary') or a.get('event_id')}'"
            ),
        )
    )
