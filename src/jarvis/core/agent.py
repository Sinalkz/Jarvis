"""Unified streaming agent engine handling tools, approvals, and voice/chat turns."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict
from datetime import datetime
from typing import Any

from jarvis.config import Settings
from jarvis.core.memory import MemoryStore
from jarvis.core.persona import ChannelType, PersonaMode, build_system_prompt
from jarvis.integrations.google_calendar.client import resolve_zone
from jarvis.providers.llm.base import LLMProvider, StreamDone, TextDelta, ToolCallsReady
from jarvis.providers.llm.router import build_llm_provider
from jarvis.tools.registry import PendingApproval, ToolRegistry

_APPROVE_WORDS = {
    "yes",
    "yeah",
    "yep",
    "yup",
    "sure",
    "ok",
    "okay",
    "confirm",
    "confirmed",
    "approve",
    "approved",
    "do it",
    "go ahead",
    "proceed",
}
_REJECT_WORDS = {"no", "nope", "cancel", "stop", "reject", "never mind", "nevermind", "abort"}
_PUNCT_STRIP = re.compile(r"[^\w\s']")


def _classify_confirmation(text: str) -> str | None:
    cleaned = _PUNCT_STRIP.sub("", text.lower()).strip()
    if cleaned in _APPROVE_WORDS:
        return "approve"
    if cleaned in _REJECT_WORDS:
        return "reject"
    return None


class ApprovalStore:
    """Tracks pending confirmation-gated tool executions per session."""

    def __init__(self) -> None:
        self._pending: dict[str, tuple[str, PendingApproval]] = {}

    def add(self, conversation_id: str, approval: PendingApproval) -> None:
        self._pending[approval.id] = (conversation_id, approval)

    def get(self, approval_id: str) -> tuple[str, PendingApproval] | None:
        return self._pending.get(approval_id)

    def latest_for_conversation(self, conversation_id: str) -> PendingApproval | None:
        matches = [item for cid, item in self._pending.values() if cid == conversation_id]
        return matches[-1] if matches else None

    def pop(self, approval_id: str) -> tuple[str, PendingApproval] | None:
        return self._pending.pop(approval_id, None)

    def list_all(self, conversation_id: str | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for cid, pending in self._pending.values():
            if conversation_id and cid != conversation_id:
                continue
            item = asdict(pending)
            item["conversation_id"] = cid
            item["risk_tier"] = pending.risk_tier.value
            out.append(item)
        return out


class AgentEngine:
    """Shared agent orchestrator for streaming text chat and real-time voice turns."""

    def __init__(
        self,
        *,
        settings: Settings,
        memory: MemoryStore,
        registry: ToolRegistry,
        approvals: ApprovalStore,
        llm_factory: Callable[[Settings, PersonaMode], LLMProvider] = build_llm_provider,
    ) -> None:
        self.settings = settings
        self.memory = memory
        self.registry = registry
        self.approvals = approvals
        self._llm_factory = llm_factory
        self._llm_cache: dict[PersonaMode, LLMProvider] = {}

    def _get_llm(self, mode: PersonaMode) -> LLMProvider:
        cached = self._llm_cache.get(mode)
        if cached is None:
            cached = self._llm_factory(self.settings, mode)
            self._llm_cache[mode] = cached
        return cached

    def _build_llm_messages(
        self,
        *,
        conversation_id: str,
        mode: PersonaMode,
        channel: ChannelType,
    ) -> list[dict[str, Any]]:
        tz = resolve_zone(self.settings.jarvis_timezone)
        now_iso = datetime.now(tz).isoformat()
        active_ideas = self.memory.list_ideas(status="exploring", limit=5)
        system_prompt = build_system_prompt(
            mode=mode,
            channel=channel,
            user_name=self.settings.jarvis_user_name,
            current_time_iso=now_iso,
            active_ideas=active_ideas,
        )
        history = self.memory.get_messages(conversation_id, limit=24)
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for msg in history:
            role = msg["role"]
            if role in ("user", "assistant"):
                messages.append({"role": role, "content": msg["content"]})
        return messages

    async def resolve_approval(
        self,
        approval_id: str,
        decision: str,
    ) -> dict[str, Any]:
        """Approve or reject a pending tool execution and record the result in conversation."""
        found = self.approvals.pop(approval_id)
        if found is None:
            return {"found": False, "error": "Pending approval not found or already resolved."}
        conversation_id, pending = found

        if decision != "approve":
            self.memory.log_tool_audit(
                tool_name=pending.tool_name,
                risk_tier=pending.risk_tier.value,
                args=pending.arguments,
                decision="rejected",
                result_summary="Rejected by user.",
            )
            msg = f"Cancelled: {pending.summary}."
            self.memory.add_message(conversation_id, "assistant", msg, channel="text")
            return {
                "found": True,
                "decision": "rejected",
                "conversation_id": conversation_id,
                "summary": pending.summary,
                "message": msg,
            }

        res = await self.registry.execute(
            pending.tool_name,
            pending.arguments,
            tool_call_id=pending.tool_call_id,
            approved=True,
            memory=self.memory,
        )
        msg = (
            f"Completed: {pending.summary}."
            if res.status == "ok"
            else f"Action failed ({pending.summary}): {res.output}"
        )
        self.memory.add_message(conversation_id, "assistant", msg, channel="text")
        return {
            "found": True,
            "decision": "approved",
            "status": res.status,
            "conversation_id": conversation_id,
            "summary": pending.summary,
            "result": res.output,
            "message": msg,
        }

    async def stream_turn(
        self,
        *,
        conversation_id: str,
        user_text: str,
        mode: PersonaMode = "jarvis",
        channel: ChannelType = "text",
        max_tool_rounds: int = 5,
    ) -> AsyncIterator[dict[str, Any]]:
        """Process one user turn across voice or text, yielding streaming agent events."""
        cleaned = user_text.strip()
        if not cleaned:
            return

        self.memory.ensure_conversation(conversation_id, mode=mode)
        self.memory.add_message(conversation_id, "user", cleaned, channel=channel)

        # Support quick verbal or typed confirmation ("yes" / "cancel") for an open gate.
        pending = self.approvals.latest_for_conversation(conversation_id)
        intent = _classify_confirmation(cleaned) if pending is not None else None
        if pending is not None and intent is not None:
            outcome = await self.resolve_approval(pending.id, intent)
            reply = outcome["message"]
            yield {"type": "approval_resolved", "approval_id": pending.id, **outcome}
            yield {"type": "text_delta", "text": reply}
            yield {
                "type": "done",
                "conversation_id": conversation_id,
                "full_text": reply,
            }
            return

        llm = self._get_llm(mode)
        messages = self._build_llm_messages(
            conversation_id=conversation_id,
            mode=mode,
            channel=channel,
        )
        tools = self.registry.openai_schemas()
        accumulated_text: list[str] = []
        executed_tools_meta: list[dict[str, Any]] = []

        for _ in range(max_tool_rounds):
            round_text: list[str] = []
            pending_calls = []

            async for ev in llm.stream_chat(messages, tools=tools or None):
                if isinstance(ev, TextDelta):
                    round_text.append(ev.text)
                    accumulated_text.append(ev.text)
                    yield {"type": "text_delta", "text": ev.text}
                elif isinstance(ev, ToolCallsReady):
                    pending_calls = ev.calls
                elif isinstance(ev, StreamDone):
                    break

            if not pending_calls:
                break

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": "".join(round_text) or None,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": tc.arguments_json},
                    }
                    for tc in pending_calls
                ],
            }
            messages.append(assistant_msg)

            for tc in pending_calls:
                try:
                    parsed_args = json.loads(tc.arguments_json) if tc.arguments_json else {}
                except json.JSONDecodeError:
                    parsed_args = {}
                if not isinstance(parsed_args, dict):
                    parsed_args = {}

                yield {
                    "type": "tool_start",
                    "name": tc.name,
                    "arguments": parsed_args,
                }
                res = await self.registry.execute(
                    tc.name,
                    parsed_args,
                    tool_call_id=tc.id,
                    memory=self.memory,
                )
                executed_tools_meta.append(
                    {"name": tc.name, "status": res.status, "arguments": parsed_args}
                )
                yield {
                    "type": "tool_result",
                    "name": tc.name,
                    "status": res.status,
                    "result": res.output,
                }

                if res.pending_approval is not None:
                    self.approvals.add(conversation_id, res.pending_approval)
                    approval_dict = asdict(res.pending_approval)
                    approval_dict["risk_tier"] = res.pending_approval.risk_tier.value
                    approval_dict["conversation_id"] = conversation_id
                    yield {"type": "approval_required", "approval": approval_dict}

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": res.output,
                    }
                )

        full_text = "".join(accumulated_text).strip()
        if not full_text and executed_tools_meta:
            full_text = "Done."
            yield {"type": "text_delta", "text": full_text}

        self.memory.add_message(
            conversation_id,
            "assistant",
            full_text,
            channel=channel,
            tool_calls=executed_tools_meta or None,
        )
        yield {
            "type": "done",
            "conversation_id": conversation_id,
            "full_text": full_text,
        }
