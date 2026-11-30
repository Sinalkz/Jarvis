"""Multi-provider LLM factory routing between xAI Grok, OpenAI, Gemini, Groq, and Ollama."""

from __future__ import annotations

import httpx

from jarvis.config import Settings
from jarvis.core.persona import PersonaMode
from jarvis.providers.llm.base import LLMProvider
from jarvis.providers.llm.mock import MockLLMProvider
from jarvis.providers.llm.openai_compat import OpenAICompatProvider

PROVIDER_ENDPOINTS: dict[str, str] = {
    "openrouter": "https://openrouter.ai/api/v1",
    "grok": "https://api.x.ai/v1",
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "groq": "https://api.groq.com/openai/v1",
}


def resolve_provider_credentials(
    settings: Settings,
    mode: PersonaMode = "jarvis",
) -> tuple[str, str, str, str]:
    """Return (provider_name, model_name, api_key, base_url) for the active configuration."""
    provider = settings.jarvis_llm_provider
    if provider == "openrouter":
        model = settings.openrouter_debate_model if mode == "debate" else settings.openrouter_model
        return (
            "openrouter",
            model,
            settings.openrouter_api_key.strip(),
            PROVIDER_ENDPOINTS["openrouter"],
        )
    if provider == "grok":
        model = settings.xai_debate_model if mode == "debate" else settings.xai_model
        return ("grok", model, settings.xai_api_key.strip(), PROVIDER_ENDPOINTS["grok"])
    if provider == "openai":
        return (
            "openai",
            settings.openai_model,
            settings.openai_api_key.strip(),
            PROVIDER_ENDPOINTS["openai"],
        )
    if provider == "gemini":
        return (
            "gemini",
            settings.gemini_model,
            settings.gemini_api_key.strip(),
            PROVIDER_ENDPOINTS["gemini"],
        )
    if provider == "groq":
        return (
            "groq",
            settings.groq_model,
            settings.groq_api_key.strip(),
            PROVIDER_ENDPOINTS["groq"],
        )
    return ("ollama", settings.ollama_model, "ollama", settings.ollama_base_url.strip())


def build_llm_provider(
    settings: Settings,
    mode: PersonaMode = "jarvis",
    *,
    http_client: httpx.AsyncClient | None = None,
) -> LLMProvider:
    """Build the configured LLMProvider, falling back cleanly when API keys are missing."""
    provider_name, model_name, api_key, base_url = resolve_provider_credentials(settings, mode=mode)
    if provider_name != "ollama" and not api_key:
        return MockLLMProvider(configured_provider=provider_name)
    if provider_name == "ollama" and not base_url:
        return MockLLMProvider(configured_provider="ollama")

    return OpenAICompatProvider(
        provider_name=provider_name,
        model_name=model_name,
        api_key=api_key,
        base_url=base_url,
        http_client=http_client,
        disable_reasoning=(provider_name == "openrouter" and not settings.openrouter_reasoning),
    )
