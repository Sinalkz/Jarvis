"""Tests for Google Calendar client, conflict detection, free slots, and confirmation gates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jarvis.integrations.google_calendar.client import (
    CalendarEvent,
    GoogleCalendarClient,
    InMemoryCalendarClient,
    compute_free_slots,
    find_schedule_conflicts,
)
from jarvis.tools.calendar_tools import register_calendar_tools
from jarvis.tools.registry import ToolRegistry


def test_conflict_detection_and_free_slots() -> None:
    events = [
        CalendarEvent(
            id="1",
            summary="Standup",
            start="2026-11-30T09:00:00+00:00",
            end="2026-11-30T09:30:00+00:00",
        ),
        CalendarEvent(
            id="2",
            summary="Architecture Review",
            start="2026-11-30T09:15:00+00:00",
            end="2026-11-30T10:15:00+00:00",
        ),
        CalendarEvent(
            id="3",
            summary="Lunch",
            start="2026-11-30T12:00:00+00:00",
            end="2026-11-30T13:00:00+00:00",
        ),
    ]
    conflicts = find_schedule_conflicts(events)
    assert len(conflicts) == 1
    assert conflicts[0]["first"] == "Standup"
    assert conflicts[0]["second"] == "Architecture Review"

    slots = compute_free_slots(events, day_date="2026-11-30", duration_minutes=45)
    assert len(slots) == 3
    assert slots[0]["start"].startswith("2026-11-30T08:00:00")
    assert slots[1]["start"].startswith("2026-11-30T10:15:00")


@pytest.mark.asyncio
async def test_calendar_tools_confirmation_flow() -> None:
    cal = InMemoryCalendarClient(
        [
            CalendarEvent(
                id="ev-1",
                summary="Dentist",
                start="2026-11-30T14:00:00+00:00",
                end="2026-11-30T15:00:00+00:00",
            )
        ]
    )
    registry = ToolRegistry()
    register_calendar_tools(registry, cal, default_timezone="UTC")

    listed = await registry.execute(
        "list_calendar_events",
        {
            "start_iso": "2026-11-30T00:00:00+00:00",
            "end_iso": "2026-12-01T00:00:00+00:00",
        },
    )
    assert listed.status == "ok"
    assert json.loads(listed.output)["count"] == 1

    created = await registry.execute(
        "create_calendar_event",
        {
            "summary": "Deep Work",
            "start_iso": "2026-11-30T16:00:00+00:00",
            "end_iso": "2026-11-30T17:30:00+00:00",
        },
    )
    assert created.status == "ok"
    created_id = json.loads(created.output)["event"]["id"]

    gated_update = await registry.execute(
        "update_calendar_event",
        {"event_id": created_id, "summary": "Deep Work v2"},
    )
    assert gated_update.status == "approval_required"

    approved_update = await registry.execute(
        "update_calendar_event",
        {"event_id": created_id, "summary": "Deep Work v2"},
        approved=True,
    )
    assert approved_update.status == "ok"
    assert json.loads(approved_update.output)["event"]["summary"] == "Deep Work v2"

    gated_del = await registry.execute("delete_calendar_event", {"event_id": created_id})
    assert gated_del.status == "approval_required"
    approved_del = await registry.execute(
        "delete_calendar_event", {"event_id": created_id}, approved=True
    )
    assert json.loads(approved_del.output)["deleted"] is True


@pytest.mark.asyncio
async def test_google_calendar_client_with_mocked_service(tmp_path: Path) -> None:
    class FakeExec:
        def __init__(self, data):
            self._data = data

        def execute(self):
            return self._data

    class FakeEvents:
        def list(self, **kwargs):
            return FakeExec(
                {
                    "items": [
                        {
                            "id": "g1",
                            "summary": "CS Lecture",
                            "start": {"dateTime": "2026-11-30T10:00:00Z"},
                            "end": {"dateTime": "2026-11-30T11:30:00Z"},
                        }
                    ]
                }
            )

    class FakeSvc:
        def events(self):
            return FakeEvents()

    client = GoogleCalendarClient(
        credentials_path=tmp_path / "creds.json",
        token_path=tmp_path / "token.json",
        service_factory=FakeSvc,
    )
    events = await client.list_events("2026-11-30T00:00:00Z", "2026-12-01T00:00:00Z")
    assert len(events) == 1
    assert events[0].summary == "CS Lecture"
