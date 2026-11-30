"""Normalized streaming protocol and event dataclasses for LLM providers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(slots=True)
class ToolCallRequest:
    """Normalized tool/function call emitted by an LLM stream."""

    id: str
    name: str
    arguments_json: str


@dataclass(slots=True)
class TextDelta:
    """Incremental assistant text token chunk."""

    text: str


@dataclass(slots=True)
class ToolCallsReady:
    """Complete list of tool calls accumulated from the assistant turn."""

    calls: list[ToolCallRequest]


@dataclass(slots=True)
class StreamDone:
    """Final event marking stream completion."""

    finish_reason: str = "stop"


LLMStreamEvent = TextDelta | ToolCallsReady | StreamDone


class LLMProvider(Protocol):
    """Protocol implemented by all Jarvis LLM adapters."""

    provider_name: str
    model_name: str

    def stream_chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
    ) -> AsyncIterator[LLMStreamEvent]:
        """Stream assistant text chunks and tool call requests."""
        ...

    async def list_models(self) -> list[str]:
        """List available model IDs for this provider."""
        ...
