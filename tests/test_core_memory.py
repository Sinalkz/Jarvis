"""Tests for configuration persistence, persona prompts, and SQLite FTS5 memory."""

from __future__ import annotations

from pathlib import Path

from jarvis.config import load_settings, mask_secret, save_runtime_settings
from jarvis.core.memory import MemoryStore
from jarvis.core.persona import build_system_prompt


def test_settings_load_and_save_runtime(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    data_dir = tmp_path / "data"
    env_file.write_text(
        f"JARVIS_DATA_DIR={data_dir}\n"
        "OPENROUTER_API_KEY=or-secret-token-12345\n"
        "XAI_API_KEY=xai-secret-token-12345\n",
        encoding="utf-8",
    )

    loaded = load_settings(env_file)
    assert loaded.openrouter_api_key == "or-secret-token-12345"
    assert loaded.xai_api_key == "xai-secret-token-12345"
    assert loaded.has_active_llm_key() is True
    assert loaded.voice_backend == "openrouter"
    assert mask_secret(loaded.xai_api_key) == "xai-...2345"

    updated = save_runtime_settings(
        {
            "jarvis_location": "San Jose",
            "xai_api_key": "xai-...2345",  # Masked placeholder must not overwrite real secret
            "elevenlabs_api_key": "el-real-key-9999",
        },
        env_file=env_file,
        current=loaded,
    )
    assert updated.jarvis_location == "San Jose"
    assert updated.xai_api_key == "xai-secret-token-12345"
    assert updated.elevenlabs_api_key == "el-real-key-9999"


def test_persona_prompts_include_mode_channel_and_ideas() -> None:
    voice_prompt = build_system_prompt(
        mode="debate",
        channel="voice",
        user_name="Sina",
        current_time_iso="2026-11-29T19:00:00Z",
        active_ideas=[
            {"id": 1, "title": "Local Mesh", "status": "exploring", "thesis": "P2P agent sync"}
        ],
    )
    assert "DEBATE" in voice_prompt
    assert "VOICE" in voice_prompt
    assert "Local Mesh" in voice_prompt
    assert "Sina" in voice_prompt


def test_memory_store_conversations_ideas_fts_and_audit(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "jarvis.db")
    try:
        conv = store.ensure_conversation("sess-1", title="Morning Plan")
        assert conv["id"] == "sess-1"

        store.add_message(
            "sess-1", "user", "Let's test edge caching for our home dashboard", "voice"
        )
        store.add_message(
            "sess-1", "assistant", "What happens when the cache goes stale?", "voice"
        )
        history = store.get_messages("sess-1")
        assert len(history) == 2
        assert history[0]["channel"] == "voice"

        idea = store.save_idea(
            title="Home Mesh Dashboard",
            thesis="Use SQLite replication across Raspberry Pi nodes",
            tags=["architecture", "homelab"],
        )
        assert idea["id"] > 0

        updated = store.add_idea_counterargument(
            idea["id"],
            "Split-brain conflict resolution needs CRDTs or a single leader",
            status="validated",
        )
        assert updated is not None
        assert updated["status"] == "validated"
        assert len(updated["counterarguments"]) == 1

        results = store.search_memory("Raspberry")
        assert len(results["ideas"]) == 1
        assert results["ideas"][0]["title"] == "Home Mesh Dashboard"

        msg_results = store.search_memory("caching")
        assert len(msg_results["messages"]) == 1

        briefing = store.save_briefing("2026-11-29", {"events": []}, "Clear morning ahead.")
        assert briefing["summary_text"] == "Clear morning ahead."

        audit_id = store.log_tool_audit(
            tool_name="update_calendar_event",
            risk_tier="mutating",
            args={"event_id": "abc"},
            decision="approved",
            result_summary="Moved event to 16:00",
        )
        assert audit_id > 0
        assert len(store.list_tool_audit()) == 1
    finally:
        store.close()
