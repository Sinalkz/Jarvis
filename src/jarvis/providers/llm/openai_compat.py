"""OpenAI-compatible streaming LLM adapter (xAI Grok, OpenAI, Gemini, Groq, Ollama)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
from openai import AsyncOpenAI

from jarvis.providers.llm.base import (
    LLMStreamEvent,
    StreamDone,
    TextDelta,
    ToolCallRequest,
    ToolCallsReady,
)


class OpenAICompatProvider:
    """Async streaming + tool-calling client over OpenAI-compatible chat completions."""

    def __init__(
        self,
        *,
        provider_name: str,
        model_name: str,
        api_key: str,
        base_url: str,
        client: AsyncOpenAI | None = None,
        http_client: httpx.AsyncClient | None = None,
        disable_reasoning: bool = False,
    ) -> None:
        self.provider_name = provider_name
        self.model_name = model_name
        self._disable_reasoning = disable_reasoning
        if client is not None:
            self._client = client
        elif http_client is not None:
            self._client = AsyncOpenAI(
                api_key=api_key,
                base_url=base_url,
                http_client=http_client,
            )
        else:
            self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.7,
    ) -> AsyncIterator[LLMStreamEvent]:
        kwargs: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "stream": True,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if self._disable_reasoning:
            kwargs["extra_body"] = {"reasoning": {"enabled": False}}

        stream = await self._client.chat.completions.create(**kwargs)
        acc: list[dict[str, str]] = []
        finish_reason = "stop"

        async for chunk in stream:
            if not getattr(chunk, "choices", None):
                continue
            choice = chunk.choices[0]
            if getattr(choice, "finish_reason", None):
                finish_reason = choice.finish_reason

            delta = choice.delta
            if getattr(delta, "content", None):
                yield TextDelta(text=delta.content)

            if getattr(delta, "tool_calls", None):
                for tc in delta.tool_calls:
                    idx = tc.index if tc.index is not None else 0
                    while len(acc) <= idx:
                        acc.append({"id": "", "name": "", "arguments": ""})
                    slot = acc[idx]
                    if getattr(tc, "id", None):
                        slot["id"] += tc.id
                    fn = getattr(tc, "function", None)
                    if fn is not None:
                        if getattr(fn, "name", None):
                            slot["name"] += fn.name
                        if getattr(fn, "arguments", None):
                            slot["arguments"] += fn.arguments

        if acc:
            calls = [
                ToolCallRequest(
                    id=item["id"] or f"call_{i}",
                    name=item["name"],
                    arguments_json=item["arguments"] or "{}",
                )
                for i, item in enumerate(acc)
                if item["name"]
            ]
            if calls:
                yield ToolCallsReady(calls=calls)

        yield StreamDone(finish_reason=finish_reason)

    async def list_models(self) -> list[str]:
        try:
            page = await self._client.models.list()
            return sorted(item.id for item in page.data if getattr(item, "id", None))
        except Exception:
            return [self.model_name]
