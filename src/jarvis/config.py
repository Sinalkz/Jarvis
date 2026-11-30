"""Cross-platform configuration and runtime settings persistence for Jarvis."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProviderName = Literal["openrouter", "grok", "openai", "gemini", "groq", "ollama"]

SECRET_ENV_KEYS = {
    "openrouter_api_key": "OPENROUTER_API_KEY",
    "xai_api_key": "XAI_API_KEY",
    "openai_api_key": "OPENAI_API_KEY",
    "gemini_api_key": "GEMINI_API_KEY",
    "groq_api_key": "GROQ_API_KEY",
    "elevenlabs_api_key": "ELEVENLABS_API_KEY",
}

ENV_KEY_MAP = {
    **SECRET_ENV_KEYS,
    "jarvis_llm_provider": "JARVIS_LLM_PROVIDER",
    "openrouter_model": "OPENROUTER_MODEL",
    "openrouter_debate_model": "OPENROUTER_DEBATE_MODEL",
    "openrouter_tts_model": "OPENROUTER_TTS_MODEL",
    "openrouter_tts_voice": "OPENROUTER_TTS_VOICE",
    "openrouter_stt_model": "OPENROUTER_STT_MODEL",
    "xai_model": "XAI_MODEL",
    "xai_debate_model": "XAI_DEBATE_MODEL",
    "openai_model": "OPENAI_MODEL",
    "gemini_model": "GEMINI_MODEL",
    "groq_model": "GROQ_MODEL",
    "ollama_base_url": "OLLAMA_BASE_URL",
    "ollama_model": "OLLAMA_MODEL",
    "elevenlabs_voice_id": "ELEVENLABS_VOICE_ID",
    "elevenlabs_tts_model": "ELEVENLABS_TTS_MODEL",
    "elevenlabs_stt_model": "ELEVENLABS_STT_MODEL",
    "jarvis_google_credentials_path": "JARVIS_GOOGLE_CREDENTIALS_PATH",
    "jarvis_google_token_path": "JARVIS_GOOGLE_TOKEN_PATH",
    "jarvis_user_name": "JARVIS_USER_NAME",
    "jarvis_location": "JARVIS_LOCATION",
    "jarvis_timezone": "JARVIS_TIMEZONE",
    "jarvis_rss_feeds": "JARVIS_RSS_FEEDS",
    "jarvis_data_dir": "JARVIS_DATA_DIR",
}


class Settings(BaseSettings):
    """Application settings loaded from environment, .env, and runtime JSON."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    jarvis_llm_provider: LLMProviderName = "openrouter"
    openrouter_api_key: str = ""
    openrouter_model: str = "deepseek/deepseek-v4.1-flash-1017"
    openrouter_debate_model: str = "deepseek/deepseek-v4.1-flash-1017"
    openrouter_tts_model: str = "elevenlabs/eleven-flash-v2.5"
    openrouter_tts_voice: str = "george"
    openrouter_stt_model: str = "elevenlabs/scribe-v2"
    openrouter_reasoning: bool = False

    xai_api_key: str = ""
    xai_model: str = "grok-4-1-fast-non-reasoning"
    xai_debate_model: str = "grok-4.7"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "llama3.2"

    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "JBFqnCBsd6RMkjVDRZzb"
    elevenlabs_tts_model: str = "eleven_flash_v2_5"
    elevenlabs_stt_model: str = "scribe_v2_realtime"

    jarvis_google_credentials_path: Path = Field(default=Path("data/credentials.json"))
    jarvis_google_token_path: Path = Field(default=Path("data/token.json"))

    jarvis_user_name: str = "Sir"
    jarvis_location: str = "Tehran"
    jarvis_timezone: str = "UTC"
    jarvis_rss_feeds: str = (
        "https://hnrss.org/frontpage,https://feeds.arstechnica.com/arstechnica/technology-lab"
    )

    jarvis_host: str = "127.0.0.1"
    jarvis_port: int = 8000
    jarvis_data_dir: Path = Field(default=Path("data"))

    @property
    def db_path(self) -> Path:
        return self.jarvis_data_dir / "jarvis.db"

    @property
    def runtime_settings_path(self) -> Path:
        return self.jarvis_data_dir / "settings.json"

    @property
    def rss_feed_list(self) -> list[str]:
        return [item.strip() for item in self.jarvis_rss_feeds.split(",") if item.strip()]

    def has_active_llm_key(self) -> bool:
        provider = self.jarvis_llm_provider
        if provider == "ollama":
            return bool(self.ollama_base_url.strip())
        key_map = {
            "openrouter": self.openrouter_api_key,
            "grok": self.xai_api_key,
            "openai": self.openai_api_key,
            "gemini": self.gemini_api_key,
            "groq": self.groq_api_key,
        }
        return bool(key_map.get(provider, "").strip())

    def has_elevenlabs_key(self) -> bool:
        return bool(self.elevenlabs_api_key.strip())

    def has_openrouter_key(self) -> bool:
        return bool(self.openrouter_api_key.strip())

    @property
    def voice_backend(self) -> str:
        if self.has_elevenlabs_key():
            return "elevenlabs"
        if self.has_openrouter_key():
            return "openrouter"
        return "browser_fallback"


def mask_secret(value: str) -> str:
    """Return a masked representation safe to return to the HUD."""
    cleaned = value.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:4]}...{cleaned[-4:]}"


def load_settings(
    env_file: Path | str = ".env",
    base_overrides: dict[str, Any] | None = None,
) -> Settings:
    """Load Settings combining .env values and persisted non-secret preferences."""
    env_path = Path(env_file)
    base_kwargs: dict[str, Any] = dict(base_overrides or {})
    if env_path.exists():
        raw_env = dotenv_values(env_path)
        for field_name, env_key in ENV_KEY_MAP.items():
            if env_key in raw_env and raw_env[env_key] is not None:
                base_kwargs[field_name] = raw_env[env_key]

    settings = Settings(_env_file=env_path if env_path.exists() else None, **base_kwargs)
    settings.jarvis_data_dir.mkdir(parents=True, exist_ok=True)

    runtime_path = settings.runtime_settings_path
    if runtime_path.exists():
        try:
            overrides = json.loads(runtime_path.read_text(encoding="utf-8"))
            if isinstance(overrides, dict):
                safe_overrides: dict[str, Any] = {}
                for k, v in overrides.items():
                    if k not in SECRET_ENV_KEYS and k in ENV_KEY_MAP:
                        if k.endswith("_path") or k.endswith("_dir"):
                            safe_overrides[k] = Path(str(v))
                        else:
                            safe_overrides[k] = v
                if safe_overrides:
                    settings = settings.model_copy(update=safe_overrides)
        except json.JSONDecodeError:
            pass

    return settings


def _write_env_updates(env_path: Path, updates: dict[str, str]) -> None:
    """Update or append KEY=VALUE lines inside a .env file without clobbering others."""
    existing_lines: list[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            val = remaining.pop(key).replace("\n", " ").strip()
            new_lines.append(f"{key}={val}")
        else:
            new_lines.append(line)

    for key, val in remaining.items():
        clean_val = val.replace("\n", " ").strip()
        new_lines.append(f"{key}={clean_val}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def save_runtime_settings(
    updates: dict[str, Any],
    env_file: Path | str = ".env",
    current: Settings | None = None,
) -> Settings:
    """Persist secret keys to .env and preferences to data/settings.json."""
    settings = current or load_settings(env_file)
    settings.jarvis_data_dir.mkdir(parents=True, exist_ok=True)
    env_path = Path(env_file)

    env_updates: dict[str, str] = {}
    json_overrides: dict[str, Any] = {}
    if settings.runtime_settings_path.exists():
        try:
            loaded = json.loads(settings.runtime_settings_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                json_overrides = loaded
        except json.JSONDecodeError:
            json_overrides = {}

    for field_name, value in updates.items():
        if value is None or field_name not in ENV_KEY_MAP:
            continue
        if field_name in SECRET_ENV_KEYS:
            # Never overwrite an existing secret with an empty mask or blank placeholder.
            str_val = str(value).strip()
            if str_val and "..." not in str_val:
                env_updates[ENV_KEY_MAP[field_name]] = str_val
        else:
            json_overrides[field_name] = str(value) if isinstance(value, Path) else value
            env_updates[ENV_KEY_MAP[field_name]] = str(value)

    if env_updates:
        _write_env_updates(env_path, env_updates)

    settings.runtime_settings_path.write_text(
        json.dumps(json_overrides, indent=2),
        encoding="utf-8",
    )
    preserved = {
        "jarvis_data_dir": settings.jarvis_data_dir,
        "jarvis_google_credentials_path": settings.jarvis_google_credentials_path,
        "jarvis_google_token_path": settings.jarvis_google_token_path,
        "jarvis_host": settings.jarvis_host,
        "jarvis_port": settings.jarvis_port,
    }
    return load_settings(env_file, base_overrides=preserved)
