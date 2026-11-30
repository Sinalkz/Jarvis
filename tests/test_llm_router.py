"""Tests for the modular LLM provider router and streaming tool-call assembly."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jarvis.config import Settings
from jarvis.providers.llm.base import StreamDone, TextDelta, ToolCallsReady
from jarvis.providers.llm.mock import MockLLMProvider
from jarvis.providers.llm.openai_compat import OpenAICompatProvider
from jarvis.providers.llm.router import build_llm_provider


def test_router_falls_back_to_mock_when_key_missing() -> None:
    settings = Settings(jarvis_llm_provider="grok", xai_api_key="")
    provider = build_llm_provider(settings)
    assert isinstance(provider, MockLLMProvider)


def test_router_selects_openrouter_deepseek_default() -> None:
    settings = Settings(
        jarvis_llm_provider="openrouter",
        openrouter_api_key="or-test-key",
    )
    provider = build_llm_provider(settings, mode="jarvis")
    assert isinstance(provider, OpenAICompatProvider)
    assert provider.provider_name == "openrouter"
    assert provider.model_name == "deepseek/deepseek-v4.1-flash-1017"
    assert provider._disable_reasoning is True

    reasoning_settings = Settings(
        jarvis_llm_provider="openrouter",
        openrouter_api_key="or-test-key",
        openrouter_reasoning=True,
    )
    reasoning_provider = build_llm_provider(reasoning_settings, mode="jarvis")
    assert isinstance(reasoning_provider, OpenAICompatProvider)
    assert reasoning_provider._disable_reasoning is False


def test_router_selects_grok_standard_and_debate_models() -> None:
    settings = Settings(
        jarvis_llm_provider="grok",
        xai_api_key="xai-test-key",
        xai_model="grok-4-1-fast-non-reasoning",
        xai_debate_model="grok-4.7",
    )
    fast = build_llm_provider(settings, mode="jarvis")
    debate = build_llm_provider(settings, mode="debate")
    assert isinstance(fast, OpenAICompatProvider)
    assert fast.model_name == "grok-4-1-fast-non-reasoning"
    assert debate.model_name == "grok-4.7"


@pytest.mark.asyncio
async def test_mock_provider_streams_chunks() -> None:
    provider = MockLLMProvider("grok")
    events = [ev async for ev in provider.stream_chat([{"role": "user", "content": "Hello"}])]
    text = "".join(ev.text for ev in events if isinstance(ev, TextDelta))
    assert "Setup Wizard" in text
    assert isinstance(events[-1], StreamDone)


@pytest.mark.asyncio
async def test_openai_compat_assembles_streaming_tool_calls() -> None:
    async def fake_stream():
        chunks = [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason=None,
                        delta=SimpleNamespace(content="Checking ", tool_calls=None),
                    )
                ]
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason=None,
                        delta=SimpleNamespace(
                            content=None,
                            tool_calls=[
                                SimpleNamespace(
                                    index=0,
                                    id="call_1",
                                    function=SimpleNamespace(name="list_cal", arguments='{"days":'),
                                )
                            ],
                        ),
                    )
                ]
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        finish_reason="tool_calls",
                        delta=SimpleNamespace(
                            content=None,
                            tool_calls=[
                                SimpleNamespace(
                                    index=0,
                                    id=None,
                                    function=SimpleNamespace(name="endar", arguments=" 1}"),
                                )
                            ],
                        ),
                    )
                ]
            ),
        ]
        for chunk in chunks:
            yield chunk

    class FakeCompletions:
        async def create(self, **kwargs):
            return fake_stream()

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions()),
        models=SimpleNamespace(),
    )
    provider = OpenAICompatProvider(
        provider_name="grok",
        model_name="grok-4-1-fast-non-reasoning",
        api_key="xai-test",
        base_url="https://api.x.ai/v1",
        client=fake_client,  # type: ignore[arg-type]
    )

    events = [ev async for ev in provider.stream_chat([{"role": "user", "content": "schedule?"}])]
    assert any(isinstance(e, TextDelta) and e.text == "Checking " for e in events)
    tool_events = [e for e in events if isinstance(e, ToolCallsReady)]
    assert len(tool_events) == 1
    assert tool_events[0].calls[0].name == "list_calendar"
    assert tool_events[0].calls[0].arguments_json == '{"days": 1}'
    assert isinstance(events[-1], StreamDone)
