"""Cross-platform CLI entry point for launching Jarvis and checking setup health."""

from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser

import uvicorn

from jarvis.config import load_settings
from jarvis.integrations.google_calendar.client import GoogleCalendarClient
from jarvis.server.app import DEFAULT_DIST_DIR


def _open_browser_soon(url: str, delay: float = 1.0) -> None:
    def _worker() -> None:
        time.sleep(delay)
        webbrowser.open(url)

    threading.Thread(target=_worker, daemon=True).start()


def cmd_doctor(env_file: str = ".env") -> int:
    """Print diagnostic readiness for Python, Web HUD bundle, LLM, ElevenLabs, and Calendar."""
    settings = load_settings(env_file)
    cal = GoogleCalendarClient(
        credentials_path=settings.jarvis_google_credentials_path,
        token_path=settings.jarvis_google_token_path,
        timezone_name=settings.jarvis_timezone,
    )
    hud_ready = (DEFAULT_DIST_DIR / "index.html").exists()
    print(f"Python:      {sys.version.split()[0]}")
    print(f"Web HUD:     {'READY' if hud_ready else 'NOT BUILT (run npm run build in frontend/)'}")
    print(
        f"LLM Brain:   {settings.jarvis_llm_provider} "
        f"({'KEY SET' if settings.has_active_llm_key() else 'SETUP NEEDED'})"
    )
    voice_label = {
        "elevenlabs": "ElevenLabs (Direct WebSocket)",
        "openrouter": "ElevenLabs via OpenRouter",
        "browser_fallback": "FALLBACK (Browser TTS)",
    }[settings.voice_backend]
    print(f"Voice:       {voice_label}")
    print(
        f"Calendar:    {'CONNECTED' if cal.is_connected() else 'NOT LINKED'} "
        f"(creds={'yes' if settings.jarvis_google_credentials_path.exists() else 'no'})"
    )
    print(f"Data dir:    {settings.jarvis_data_dir.resolve()}")
    return 0


def cmd_serve(
    *,
    host: str,
    port: int,
    reload: bool,
    open_browser: bool,
) -> int:
    url = f"http://{host}:{port}"
    if open_browser:
        _open_browser_soon(url)
    uvicorn.run(
        "jarvis.server.app:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    settings = load_settings()
    parser = argparse.ArgumentParser(prog="jarvis", description="J.A.R.V.I.S. personal assistant")
    sub = parser.add_subparsers(dest="command")

    serve_p = sub.add_parser("serve", help="Start Jarvis backend and Web HUD")
    serve_p.add_argument("--host", default=settings.jarvis_host)
    serve_p.add_argument("--port", type=int, default=settings.jarvis_port)
    serve_p.add_argument("--reload", action="store_true")
    serve_p.add_argument("--no-browser", action="store_true")

    sub.add_parser("doctor", help="Inspect runtime readiness and credentials")

    args = parser.parse_args(argv)
    if args.command == "doctor":
        return cmd_doctor()

    host = getattr(args, "host", settings.jarvis_host)
    port = getattr(args, "port", settings.jarvis_port)
    reload = bool(getattr(args, "reload", False))
    no_browser = bool(getattr(args, "no_browser", False))
    return cmd_serve(host=host, port=port, reload=reload, open_browser=not no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
