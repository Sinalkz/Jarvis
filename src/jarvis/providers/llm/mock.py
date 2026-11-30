"""Graceful fallback LLM provider used when API keys are not configured yet."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from jarvis.providers.llm.base import LLMStreamEvent, StreamDone, TextDelta


class MockLLMProvider:
    """Fallback conversational provider for setup guidance and offline smoke runs."""

    def __init__(self, configured_provider: str = "grok") -> None:
        self.provider_name = f"{configured_provider} (unconfigured)"
        self.model_name = "offline-setup-fallback"
        self._configured_provider = configured_provider

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
    ) -> AsyncIterator[LLMStreamEvent]:
        last_user = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                last_user = str(msg.get("content", "")).strip()
                break

        reply = (
            f"I'm currently running in setup mode because no API key is set for "
            f"{self._configured_provider}. Open the Setup Wizard in the top bar to add your "
            f"xAI Grok or alternative LLM key, and I'll be up to full speed immediately."
        )
        if last_user:
            reply = f"Noted regarding '{last_user[:80]}'. {reply}"

        for word in reply.split(" "):
            yield TextDelta(text=word + " ")
            await asyncio.sleep(0.005)
        yield StreamDone(finish_reason="stop")

    async def list_models(self) -> list[str]:
        return [self.model_name]
