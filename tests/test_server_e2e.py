"""End-to-end tests for AgentEngine, REST endpoints, approvals, briefings, and /ws/voice."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from jarvis.config import Settings
from jarvis.core.persona import PersonaMode
from jarvis.integrations.google_calendar.client import CalendarEvent, InMemoryCalendarClient
from jarvis.providers.llm.base import (
    LLMStreamEvent,
    StreamDone,
    TextDelta,
    ToolCallRequest,
    ToolCallsReady,
)


class ScriptedLLMProvider:
    """Deterministic LLM test double supporting multi-round tool calls."""

    def __init__(self, mode: PersonaMode = "jarvis") -> None:
        self.provider_name = "scripted"
        self.model_name = "grok-test"
        self.mode = mode

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
    ) -> AsyncIterator[LLMStreamEvent]:
        last = messages[-1]
        if last.get("role") == "tool":
            payload = json.loads(last["content"])
            if payload.get("status") == "approval_required":
                yield TextDelta(text=f"Please confirm: {payload['summary']}")
                yield StreamDone()
                return
            yield TextDelta(text="Tool completed cleanly.")
            yield StreamDone()
            return

        user_msg = str(last.get("content", "")).lower()
        if "move dentist" in user_msg:
            yield ToolCallsReady(
                calls=[
                    ToolCallRequest(
                        id="tc_move_1",
                        name="update_calendar_event",
                        arguments_json=json.dumps(
                            {
                                "event_id": "ev-1",
                                "start_iso": "2026-11-30T16:00:00+00:00",
                                "end_iso": "2026-11-30T17:00:00+00:00",
                            }
                        ),
                    )
                ]
            )
            yield StreamDone(finish_reason="tool_calls")
            return

        yield TextDelta(text="I disagree slightly — let's test that assumption.")
        yield StreamDone()

    async def list_models(self) -> list[str]:
        return ["grok-test", "grok-4.7"]


def _build_test_app(tmp_path: Path):
    from jarvis.server.app import create_app

    today = datetime.now(UTC).date().isoformat()
    cal = InMemoryCalendarClient(
        [
            CalendarEvent(
                id="ev-1",
                summary="Dentist",
                start=f"{today}T14:00:00+00:00",
                end=f"{today}T15:00:00+00:00",
            )
        ]
    )

    def transport_handler(request: httpx.Request) -> httpx.Response:
        if "geocoding-api" in str(request.url):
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
        if "api.open-meteo.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "current": {
                        "temperature_2m": 20.0,
                        "apparent_temperature": 19.0,
                        "weather_code": 0,
                    },
                    "daily": {"temperature_2m_max": [22.0], "temperature_2m_min": [10.0]},
                },
            )
        return httpx.Response(200, text="<rss><channel><title>Feed</title></channel></rss>")

    settings = Settings(
        _env_file=None,
        jarvis_data_dir=tmp_path / "data",
        jarvis_google_credentials_path=tmp_path / "data" / "credentials.json",
        jarvis_google_token_path=tmp_path / "data" / "token.json",
        jarvis_rss_feeds="https://example.com/rss",
        openrouter_api_key="",
        elevenlabs_api_key="",
        xai_api_key="",
    )
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(transport_handler))
    app = create_app(
        settings=settings,
        env_file=tmp_path / ".env",
        calendar_provider=cal,
        llm_factory=lambda s, m: ScriptedLLMProvider(m),
        http_client=http_client,
    )
    return app, cal


def test_settings_masking_update_and_credentials_upload(tmp_path: Path) -> None:
    app, _ = _build_test_app(tmp_path)
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["status"] == "ok"

        saved = client.put(
            "/api/settings",
            json={"jarvis_user_name": "Sina", "xai_api_key": "xai-supersecret-9876"},
        )
        assert saved.status_code == 200
        data = saved.json()
        assert data["jarvis_user_name"] == "Sina"
        assert data["xai_api_key"] == "xai-...9876"
        assert data["has_xai_api_key"] is True

        bad_creds = client.post("/api/calendar/credentials", json={"credentials_json": "{}"})
        assert bad_creds.status_code == 400

        ok_creds = client.post(
            "/api/calendar/credentials",
            json={"credentials_json": json.dumps({"installed": {"client_id": "abc"}})},
        )
        assert ok_creds.status_code == 200
        assert ok_creds.json()["saved"] is True
        assert (tmp_path / "data" / "credentials.json").exists()


def test_chat_confirmation_gate_button_and_verbal_flow(tmp_path: Path) -> None:
    app, cal = _build_test_app(tmp_path)
    with TestClient(app) as client:
        # 1. Trigger confirmation gate via chat
        r1 = client.post("/api/chat", json={"message": "Move dentist to 4pm"})
        assert r1.status_code == 200
        body = r1.json()
        cid = body["conversation_id"]
        approval_events = [e for e in body["events"] if e["type"] == "approval_required"]
        assert len(approval_events) == 1
        approval_id = approval_events[0]["approval"]["id"]

        # Approve via REST button endpoint
        r2 = client.post(f"/api/approvals/{approval_id}", json={"decision": "approve"})
        assert r2.status_code == 200
        assert r2.json()["decision"] == "approved"
        assert cal._events["ev-1"].start == "2026-11-30T16:00:00+00:00"

        # 2. Trigger again and confirm verbally via chat ("yes")
        r3 = client.post("/api/chat", json={"conversation_id": cid, "message": "Move dentist"})
        assert r3.status_code == 200
        r4 = client.post("/api/chat", json={"conversation_id": cid, "message": "yes"})
        assert r4.status_code == 200
        assert "Completed:" in r4.json()["reply"]

        # Verify audit log recorded both
        audit = client.get("/api/audit").json()["entries"]
        assert any(entry["decision"] == "approved" for entry in audit)


def test_briefing_ideas_and_voice_websocket(tmp_path: Path) -> None:
    app, _ = _build_test_app(tmp_path)
    with TestClient(app) as client:
        idea = client.post(
            "/api/ideas",
            json={"title": "Voice First", "thesis": "Keep TTS streaming tight"},
        ).json()["idea"]
        assert idea["id"] > 0

        briefing = client.post("/api/briefings/refresh").json()["briefing"]
        assert briefing["payload"]["weather"]["temperature_c"] == 20.0
        assert len(briefing["payload"]["ideas"]) == 1

        with client.websocket_connect("/ws/voice?mode=debate") as ws:
            session_ev = ws.receive_json()
            assert session_ev["type"] == "session"

            ws.send_json({"type": "text_turn", "text": "Challenge my microservices idea"})
            seen_types = []
            while True:
                msg = ws.receive_json()
                seen_types.append(msg["type"])
                if msg["type"] == "state" and msg["state"] == "idle":
                    break
            assert "assistant_delta" in seen_types
            assert "browser_tts" in seen_types

            ws.send_json({"type": "interrupt"})
            inter = ws.receive_json()
            assert inter["type"] == "interrupted"
