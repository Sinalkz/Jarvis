"""FastAPI application factory mounting API, WebSocket voice, and bundled Web HUD."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from jarvis.config import Settings
from jarvis.core.persona import PersonaMode
from jarvis.integrations.google_calendar.client import CalendarProvider
from jarvis.providers.llm.base import LLMProvider
from jarvis.providers.llm.router import build_llm_provider
from jarvis.server.routes_chat import router as chat_router
from jarvis.server.routes_settings import router as settings_router
from jarvis.server.routes_voice import router as voice_router
from jarvis.server.state import AppContainer

DEFAULT_DIST_DIR = Path(__file__).resolve().parents[3] / "frontend" / "dist"


def create_app(
    *,
    settings: Settings | None = None,
    env_file: Path | str = ".env",
    calendar_provider: CalendarProvider | None = None,
    llm_factory: Callable[[Settings, PersonaMode], LLMProvider] = build_llm_provider,
    http_client: httpx.AsyncClient | None = None,
    dist_dir: Path | None = None,
) -> FastAPI:
    """Create a configured FastAPI application instance."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = AppContainer(
            settings=settings,
            env_file=env_file,
            calendar_provider=calendar_provider,
            llm_factory=llm_factory,
            http_client=http_client,
        )
        app.state.container = container

        async def _warmup_connections() -> None:
            if container.settings.has_openrouter_key() and container._owns_http_client:
                with contextlib.suppress(Exception):
                    key = container.settings.openrouter_api_key
                    await container.http_client.get(
                        "https://openrouter.ai/api/v1/models",
                        headers={"Authorization": f"Bearer {key}"},
                        timeout=5.0,
                    )

        warmup_task = asyncio.create_task(_warmup_connections())
        try:
            yield
        finally:
            if not warmup_task.done():
                warmup_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await warmup_task
            await container.aclose()

    app = FastAPI(title="J.A.R.V.I.S.", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(chat_router)
    app.include_router(settings_router)
    app.include_router(voice_router)

    static_root = dist_dir if dist_dir is not None else DEFAULT_DIST_DIR
    if static_root.exists() and (static_root / "index.html").exists():
        assets_dir = static_root / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            candidate = (static_root / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and static_root.resolve() in candidate.parents
            ):
                return FileResponse(str(candidate))
            return FileResponse(str(static_root / "index.html"))

    return app
