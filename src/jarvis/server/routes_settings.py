"""Setup Wizard, health diagnostics, voice/model discovery, and Google Calendar auth."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from jarvis.config import LLMProviderName, mask_secret, save_runtime_settings
from jarvis.integrations.google_calendar.client import GoogleCalendarClient
from jarvis.providers.llm.router import build_llm_provider
from jarvis.providers.voice.elevenlabs_tts import list_elevenlabs_voices
from jarvis.server.state import AppContainer

router = APIRouter(prefix="/api", tags=["settings"])


def _container(request: Request) -> AppContainer:
    return request.app.state.container


class SettingsUpdateBody(BaseModel):
    jarvis_llm_provider: LLMProviderName | None = None
    openrouter_api_key: str | None = None
    openrouter_model: str | None = None
    openrouter_debate_model: str | None = None
    openrouter_tts_model: str | None = None
    openrouter_tts_voice: str | None = None
    openrouter_stt_model: str | None = None
    xai_api_key: str | None = None
    xai_model: str | None = None
    xai_debate_model: str | None = None
    openai_api_key: str | None = None
    openai_model: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    groq_api_key: str | None = None
    groq_model: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None
    elevenlabs_api_key: str | None = None
    elevenlabs_voice_id: str | None = None
    elevenlabs_tts_model: str | None = None
    elevenlabs_stt_model: str | None = None
    jarvis_user_name: str | None = None
    jarvis_location: str | None = None
    jarvis_timezone: str | None = None
    jarvis_rss_feeds: str | None = None


class GoogleCredentialsBody(BaseModel):
    credentials_json: str


@router.get("/health")
def health_check(request: Request) -> dict[str, Any]:
    c = _container(request)
    s = c.settings
    cal_status = c.calendar.status_summary()
    return {
        "status": "ok",
        "llm_provider": s.jarvis_llm_provider,
        "llm_configured": s.has_active_llm_key(),
        "elevenlabs_configured": s.has_elevenlabs_key(),
        "openrouter_voice_configured": s.has_openrouter_key(),
        "voice_backend": s.voice_backend,
        "calendar": cal_status,
    }


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    c = _container(request)
    s = c.settings
    return {
        "jarvis_llm_provider": s.jarvis_llm_provider,
        "openrouter_api_key": mask_secret(s.openrouter_api_key),
        "has_openrouter_api_key": bool(s.openrouter_api_key.strip()),
        "openrouter_model": s.openrouter_model,
        "openrouter_debate_model": s.openrouter_debate_model,
        "openrouter_tts_model": s.openrouter_tts_model,
        "openrouter_tts_voice": s.openrouter_tts_voice,
        "openrouter_stt_model": s.openrouter_stt_model,
        "xai_api_key": mask_secret(s.xai_api_key),
        "has_xai_api_key": bool(s.xai_api_key.strip()),
        "xai_model": s.xai_model,
        "xai_debate_model": s.xai_debate_model,
        "openai_api_key": mask_secret(s.openai_api_key),
        "has_openai_api_key": bool(s.openai_api_key.strip()),
        "openai_model": s.openai_model,
        "gemini_api_key": mask_secret(s.gemini_api_key),
        "has_gemini_api_key": bool(s.gemini_api_key.strip()),
        "gemini_model": s.gemini_model,
        "groq_api_key": mask_secret(s.groq_api_key),
        "has_groq_api_key": bool(s.groq_api_key.strip()),
        "groq_model": s.groq_model,
        "ollama_base_url": s.ollama_base_url,
        "ollama_model": s.ollama_model,
        "elevenlabs_api_key": mask_secret(s.elevenlabs_api_key),
        "has_elevenlabs_api_key": bool(s.elevenlabs_api_key.strip()),
        "elevenlabs_voice_id": s.elevenlabs_voice_id,
        "elevenlabs_tts_model": s.elevenlabs_tts_model,
        "elevenlabs_stt_model": s.elevenlabs_stt_model,
        "jarvis_user_name": s.jarvis_user_name,
        "jarvis_location": s.jarvis_location,
        "jarvis_timezone": s.jarvis_timezone,
        "jarvis_rss_feeds": s.jarvis_rss_feeds,
        "calendar": c.calendar.status_summary(),
    }


@router.put("/settings")
def update_settings(request: Request, body: SettingsUpdateBody) -> dict[str, Any]:
    c = _container(request)
    updates = body.model_dump(exclude_none=True)
    new_settings = save_runtime_settings(
        updates,
        env_file=c.env_file,
        current=c.settings,
    )
    c.reload(new_settings)
    return get_settings(request)


@router.get("/models")
async def list_llm_models(request: Request) -> dict[str, Any]:
    c = _container(request)
    provider = build_llm_provider(c.settings, mode="jarvis")
    models = await provider.list_models()
    return {
        "provider": provider.provider_name,
        "active_model": provider.model_name,
        "models": models,
    }


@router.get("/voices")
async def list_voices(request: Request) -> dict[str, Any]:
    c = _container(request)
    if not c.settings.has_elevenlabs_key():
        return {
            "configured": False,
            "voices": [
                {
                    "voice_id": c.settings.elevenlabs_voice_id,
                    "name": "George / Default Preset",
                    "category": "preset",
                    "preview_url": "",
                }
            ],
        }
    try:
        voices = await list_elevenlabs_voices(c.settings.elevenlabs_api_key)
        return {"configured": True, "voices": voices}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ElevenLabs lookup failed: {exc}") from exc


@router.post("/calendar/credentials")
def upload_calendar_credentials(
    request: Request,
    body: GoogleCredentialsBody,
) -> dict[str, Any]:
    c = _container(request)
    try:
        parsed = json.loads(body.credentials_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON format") from exc

    if not isinstance(parsed, dict) or ("installed" not in parsed and "web" not in parsed):
        raise HTTPException(
            status_code=400,
            detail=(
                "Expected Google OAuth Desktop credentials JSON containing an 'installed' block."
            ),
        )

    creds_path = c.settings.jarvis_google_credentials_path
    creds_path.parent.mkdir(parents=True, exist_ok=True)
    creds_path.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    return {"saved": True, "calendar": c.calendar.status_summary()}


@router.post("/calendar/auth")
async def trigger_calendar_auth(request: Request) -> dict[str, Any]:
    c = _container(request)
    if not isinstance(c.calendar, GoogleCalendarClient):
        return {"connected": c.calendar.is_connected(), "calendar": c.calendar.status_summary()}
    try:
        auth_url = c.calendar.start_browser_auth()
        return {
            "connected": c.calendar.is_connected(),
            "auth_url": auth_url,
            "calendar": c.calendar.status_summary(),
        }
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"OAuth flow failed: {exc}") from exc
