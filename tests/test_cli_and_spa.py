"""Tests for Jarvis CLI diagnostics and bundled SPA static serving."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from jarvis.cli import cmd_doctor
from jarvis.config import Settings
from jarvis.integrations.google_calendar.client import InMemoryCalendarClient
from jarvis.server.app import DEFAULT_DIST_DIR, create_app


def test_cli_doctor_reports_status(tmp_path: Path, capsys) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"JARVIS_DATA_DIR={tmp_path / 'data'}\n", encoding="utf-8")
    code = cmd_doctor(str(env_file))
    assert code == 0
    out = capsys.readouterr().out
    assert "LLM Brain:" in out
    assert "ElevenLabs:" in out
    assert "Calendar:" in out


def test_bundled_spa_routes_and_worklet_served(tmp_path: Path) -> None:
    assert (DEFAULT_DIST_DIR / "index.html").exists(), "Run frontend build before SPA test"
    app = create_app(
        settings=Settings(jarvis_data_dir=tmp_path / "data"),
        env_file=tmp_path / ".env",
        calendar_provider=InMemoryCalendarClient(),
        dist_dir=DEFAULT_DIST_DIR,
    )
    with TestClient(app) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert "J.A.R.V.I.S." in root.text

        worklet = client.get("/pcm-processor.js")
        assert worklet.status_code == 200
        assert "pcm-processor" in worklet.text

        manifest = client.get("/manifest.webmanifest")
        assert manifest.status_code == 200
        assert "J.A.R.V.I.S." in manifest.text

        # Unknown frontend path falls back to SPA index.html
        spa_fallback = client.get("/some/client/route")
        assert spa_fallback.status_code == 200
        assert "J.A.R.V.I.S." in spa_fallback.text
