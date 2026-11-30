"""REST and SSE endpoints for chat, conversations, briefings, calendar, and approvals."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from jarvis.core.persona import PersonaMode
from jarvis.integrations.google_calendar.client import find_schedule_conflicts, resolve_zone
from jarvis.server.state import AppContainer


def _container(request: Request) -> AppContainer:
    return request.app.state.container


class CreateConversationBody(BaseModel):
    title: str = "Jarvis Session"
    mode: PersonaMode = "jarvis"


class ChatBody(BaseModel):
    conversation_id: str | None = None
    message: str = Field(min_length=1)
    mode: PersonaMode = "jarvis"


class CreateIdeaBody(BaseModel):
    title: str = Field(min_length=1)
    thesis: str = Field(min_length=1)
    status: Literal["exploring", "validated", "parked"] = "exploring"
    tags: list[str] = Field(default_factory=list)


class CounterargumentBody(BaseModel):
    counterargument: str = Field(min_length=1)
    status: Literal["exploring", "validated", "parked"] | None = None


class ApprovalDecisionBody(BaseModel):
    decision: Literal["approve", "reject"]


router = APIRouter(prefix="/api", tags=["jarvis"])


@router.get("/conversations")
def list_conversations(request: Request) -> dict[str, Any]:
    c = _container(request)
    return {"conversations": c.memory.list_conversations()}


@router.post("/conversations")
def create_conversation(request: Request, body: CreateConversationBody) -> dict[str, Any]:
    c = _container(request)
    conv = c.memory.ensure_conversation(title=body.title, mode=body.mode)
    return {"conversation": conv}


@router.get("/conversations/{conversation_id}/messages")
def get_messages(request: Request, conversation_id: str) -> dict[str, Any]:
    c = _container(request)
    return {
        "conversation_id": conversation_id,
        "messages": c.memory.get_messages(conversation_id, limit=80),
        "pending_approvals": c.approvals.list_all(conversation_id),
    }


@router.post("/chat")
async def chat_once(request: Request, body: ChatBody) -> dict[str, Any]:
    c = _container(request)
    conv = c.memory.ensure_conversation(body.conversation_id, mode=body.mode)
    cid = conv["id"]
    events: list[dict[str, Any]] = []
    full_text = ""
    async for ev in c.agent.stream_turn(
        conversation_id=cid,
        user_text=body.message,
        mode=body.mode,
        channel="text",
    ):
        events.append(ev)
        if ev["type"] == "done":
            full_text = ev["full_text"]
    return {
        "conversation_id": cid,
        "reply": full_text,
        "events": events,
    }


@router.post("/chat/stream")
async def chat_stream(request: Request, body: ChatBody) -> StreamingResponse:
    c = _container(request)
    conv = c.memory.ensure_conversation(body.conversation_id, mode=body.mode)
    cid = conv["id"]

    async def event_generator():
        yield f"data: {json.dumps({'type': 'session', 'conversation_id': cid})}\n\n"
        async for ev in c.agent.stream_turn(
            conversation_id=cid,
            user_text=body.message,
            mode=body.mode,
            channel="text",
        ):
            yield f"data: {json.dumps(ev)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/ideas")
def list_ideas(request: Request, status: str | None = None) -> dict[str, Any]:
    c = _container(request)
    return {"ideas": c.memory.list_ideas(status=status, limit=40)}


@router.post("/ideas")
def create_idea(request: Request, body: CreateIdeaBody) -> dict[str, Any]:
    c = _container(request)
    idea = c.memory.save_idea(
        title=body.title,
        thesis=body.thesis,
        status=body.status,
        tags=body.tags,
    )
    return {"idea": idea}


@router.post("/ideas/{idea_id}/counterargument")
def add_counterargument(
    request: Request,
    idea_id: int,
    body: CounterargumentBody,
) -> dict[str, Any]:
    c = _container(request)
    updated = c.memory.add_idea_counterargument(
        idea_id=idea_id,
        counterargument=body.counterargument,
        status=body.status,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Idea not found")
    return {"idea": updated}


@router.get("/briefings/today")
async def get_today_briefing(request: Request) -> dict[str, Any]:
    c = _container(request)
    briefing = await c.briefing_service.generate_daily_briefing(force_refresh=False)
    return {"briefing": briefing}


@router.post("/briefings/refresh")
async def refresh_briefing(request: Request) -> dict[str, Any]:
    c = _container(request)
    briefing = await c.briefing_service.generate_daily_briefing(force_refresh=True)
    return {"briefing": briefing}


@router.get("/calendar/events")
async def get_calendar_events(request: Request, days: int = 2) -> dict[str, Any]:
    c = _container(request)
    if not c.calendar.is_connected():
        return {"connected": False, "events": [], "conflicts": []}
    tz = resolve_zone(c.settings.jarvis_timezone)
    now = datetime.now(tz)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = day_start + timedelta(days=max(1, min(days, 14)))
    events = await c.calendar.list_events(day_start.isoformat(), end.isoformat())
    conflicts = find_schedule_conflicts(events, c.settings.jarvis_timezone)
    return {
        "connected": True,
        "events": [e.to_dict() for e in events],
        "conflicts": conflicts,
    }


@router.get("/approvals")
def list_approvals(request: Request, conversation_id: str | None = None) -> dict[str, Any]:
    c = _container(request)
    return {"approvals": c.approvals.list_all(conversation_id)}


@router.post("/approvals/{approval_id}")
async def resolve_approval(
    request: Request,
    approval_id: str,
    body: ApprovalDecisionBody,
) -> dict[str, Any]:
    c = _container(request)
    outcome = await c.agent.resolve_approval(approval_id, body.decision)
    if not outcome.get("found"):
        raise HTTPException(status_code=404, detail=outcome.get("error", "Not found"))
    return outcome


@router.get("/tools")
def list_tools(request: Request) -> dict[str, Any]:
    c = _container(request)
    return {
        "tools": c.registry.list_tools(),
        "mcp_servers": c.mcp_bridge.registered_servers,
    }


@router.get("/audit")
def list_audit_log(request: Request) -> dict[str, Any]:
    c = _container(request)
    return {"entries": c.memory.list_tool_audit(limit=50)}
