"""Local SQLite + FTS5 persistence for conversations, ideas, briefings, and audit logs."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class MemoryStore:
    """Thread-safe SQLite store with full-text search over conversations and ideas."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                PRAGMA journal_mode = WAL;
                PRAGMA foreign_keys = ON;

                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'jarvis',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    channel TEXT NOT NULL DEFAULT 'text',
                    tool_calls_json TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                    content,
                    conversation_id UNINDEXED,
                    content='messages',
                    content_rowid='id'
                );

                CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
                    INSERT INTO messages_fts(rowid, content, conversation_id)
                    VALUES (new.id, new.content, new.conversation_id);
                END;

                CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
                    INSERT INTO messages_fts(messages_fts, rowid, content, conversation_id)
                    VALUES ('delete', old.id, old.content, old.conversation_id);
                END;

                CREATE TABLE IF NOT EXISTS ideas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    thesis TEXT NOT NULL,
                    counterarguments_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'exploring',
                    tags TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS ideas_fts USING fts5(
                    title,
                    thesis,
                    counterarguments_json,
                    content='ideas',
                    content_rowid='id'
                );

                CREATE TRIGGER IF NOT EXISTS ideas_ai AFTER INSERT ON ideas BEGIN
                    INSERT INTO ideas_fts(rowid, title, thesis, counterarguments_json)
                    VALUES (new.id, new.title, new.thesis, new.counterarguments_json);
                END;

                CREATE TRIGGER IF NOT EXISTS ideas_au AFTER UPDATE ON ideas BEGIN
                    INSERT INTO ideas_fts(ideas_fts, rowid, title, thesis, counterarguments_json)
                    VALUES ('delete', old.id, old.title, old.thesis, old.counterarguments_json);
                    INSERT INTO ideas_fts(rowid, title, thesis, counterarguments_json)
                    VALUES (new.id, new.title, new.thesis, new.counterarguments_json);
                END;

                CREATE TRIGGER IF NOT EXISTS ideas_ad AFTER DELETE ON ideas BEGIN
                    INSERT INTO ideas_fts(ideas_fts, rowid, title, thesis, counterarguments_json)
                    VALUES ('delete', old.id, old.title, old.thesis, old.counterarguments_json);
                END;

                CREATE TABLE IF NOT EXISTS briefings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    briefing_date TEXT NOT NULL UNIQUE,
                    payload_json TEXT NOT NULL,
                    summary_text TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tool_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tool_name TEXT NOT NULL,
                    risk_tier TEXT NOT NULL,
                    args_json TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    result_summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def ensure_conversation(
        self,
        conversation_id: str | None = None,
        title: str = "Jarvis Session",
        mode: str = "jarvis",
    ) -> dict[str, Any]:
        cid = conversation_id or str(uuid.uuid4())
        now = _utc_now_iso()
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (cid,),
            ).fetchone()
            if row:
                return dict(row)
            self._conn.execute(
                """
                INSERT INTO conversations (id, title, mode, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (cid, title, mode, now, now),
            )
            created = self._conn.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (cid,),
            ).fetchone()
            assert created is not None
            return dict(created)

    def list_conversations(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM conversations ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        channel: str = "text",
        tool_calls: list[dict[str, Any]] | None = None,
    ) -> int:
        now = _utc_now_iso()
        self.ensure_conversation(conversation_id)
        tool_json = json.dumps(tool_calls) if tool_calls else None
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO messages (
                    conversation_id, role, content, channel, tool_calls_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, role, content, channel, tool_json, now),
            )
            self._conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            return int(cur.lastrowid or 0)

    def get_messages(self, conversation_id: str, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, conversation_id, role, content, channel, tool_calls_json, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (conversation_id, limit),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for row in reversed(rows):
            item = dict(row)
            raw_tc = item.pop("tool_calls_json", None)
            item["tool_calls"] = json.loads(raw_tc) if raw_tc else None
            results.append(item)
        return results

    def save_idea(
        self,
        title: str,
        thesis: str,
        status: str = "exploring",
        tags: list[str] | None = None,
        counterarguments: list[str] | None = None,
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        tags_str = ",".join(t.strip() for t in (tags or []) if t.strip())
        counters = json.dumps(counterarguments or [])
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO ideas (
                    title, thesis, counterarguments_json, status, tags, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (title.strip(), thesis.strip(), counters, status, tags_str, now, now),
            )
            idea_id = int(cur.lastrowid or 0)
        return self.get_idea(idea_id)  # type: ignore[return-value]

    def get_idea(self, idea_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM ideas WHERE id = ?", (idea_id,)).fetchone()
            if not row:
                return None
            return self._normalize_idea(row)

    def add_idea_counterargument(
        self,
        idea_id: int,
        counterargument: str,
        status: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._conn:
            row = self._conn.execute("SELECT * FROM ideas WHERE id = ?", (idea_id,)).fetchone()
            if not row:
                return None
            counters = json.loads(row["counterarguments_json"])
            counters.append(counterargument.strip())
            next_status = status or row["status"]
            now = _utc_now_iso()
            self._conn.execute(
                """
                UPDATE ideas
                SET counterarguments_json = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(counters), next_status, now, idea_id),
            )
        return self.get_idea(idea_id)

    def list_ideas(self, status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            if status:
                rows = self._conn.execute(
                    "SELECT * FROM ideas WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM ideas ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._normalize_idea(r) for r in rows]

    def search_memory(self, query: str, limit: int = 8) -> dict[str, list[dict[str, Any]]]:
        """Full-text search across ideas and past message history."""
        tokens = [tok for tok in query.replace('"', " ").split() if tok.isalnum()]
        if not tokens:
            return {"ideas": [], "messages": []}
        fts_query = " OR ".join(f'"{tok}"*' for tok in tokens[:6])
        with self._lock:
            idea_rows = self._conn.execute(
                """
                SELECT ideas.* FROM ideas_fts
                JOIN ideas ON ideas_fts.rowid = ideas.id
                WHERE ideas_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
            msg_rows = self._conn.execute(
                """
                SELECT messages.id, messages.conversation_id, messages.role,
                       messages.content, messages.channel, messages.created_at
                FROM messages_fts
                JOIN messages ON messages_fts.rowid = messages.id
                WHERE messages_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
        return {
            "ideas": [self._normalize_idea(r) for r in idea_rows],
            "messages": [dict(r) for r in msg_rows],
        }

    def save_briefing(
        self,
        briefing_date: str,
        payload: dict[str, Any],
        summary_text: str,
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        payload_json = json.dumps(payload)
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO briefings (briefing_date, payload_json, summary_text, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(briefing_date) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    summary_text = excluded.summary_text,
                    created_at = excluded.created_at
                """,
                (briefing_date, payload_json, summary_text, now),
            )
        return self.get_briefing(briefing_date)  # type: ignore[return-value]

    def get_briefing(self, briefing_date: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM briefings WHERE briefing_date = ?",
                (briefing_date,),
            ).fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "briefing_date": row["briefing_date"],
                "payload": json.loads(row["payload_json"]),
                "summary_text": row["summary_text"],
                "created_at": row["created_at"],
            }

    def log_tool_audit(
        self,
        *,
        tool_name: str,
        risk_tier: str,
        args: dict[str, Any],
        decision: str,
        result_summary: str,
    ) -> int:
        now = _utc_now_iso()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO tool_audit_log (
                    tool_name, risk_tier, args_json, decision, result_summary, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tool_name, risk_tier, json.dumps(args), decision, result_summary, now),
            )
            return int(cur.lastrowid or 0)

    def list_tool_audit(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tool_audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["args"] = json.loads(item.pop("args_json"))
            results.append(item)
        return results

    @staticmethod
    def _normalize_idea(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "thesis": row["thesis"],
            "counterarguments": json.loads(row["counterarguments_json"]),
            "status": row["status"],
            "tags": [t for t in row["tags"].split(",") if t],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
