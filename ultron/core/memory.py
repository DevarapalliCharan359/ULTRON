"""Persistent SQLite memory store for ULTRON AI Butler (projects, tasks, notes, history)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from ultron.core.archive_search import (
    detect_message_flags,
    extract_message_topics,
    parse_temporal_filter_days,
    safe_fts_query,
    score_archive_candidates,
)

MAX_STORED_MESSAGE_CHARS = 200_000


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class ButlerMemory:
    """Thread-safe SQLite store for user projects, tasks, notes, and chat history."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    name TEXT PRIMARY KEY,
                    path TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    stack TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    project_name TEXT DEFAULT '',
                    priority TEXT DEFAULT 'normal',
                    status TEXT DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    completed_at TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT DEFAULT '',
                    content TEXT NOT NULL,
                    project_name TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT DEFAULT 'default',
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS schedules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    run_at TEXT NOT NULL,
                    interval_sec INTEGER DEFAULT 0,
                    enabled INTEGER DEFAULT 1,
                    last_run_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS action_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    undo_kind TEXT DEFAULT '',
                    undo_payload TEXT DEFAULT '{}',
                    undone INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS subconscious_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    fact TEXT NOT NULL,
                    confidence REAL DEFAULT 0.85,
                    hits INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS subconscious_feed (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS goal_runs (
                    id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    status TEXT DEFAULT 'running',
                    plan_json TEXT DEFAULT '[]',
                    steps_json TEXT DEFAULT '[]',
                    final_reply TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS episodic_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    resolution TEXT NOT NULL,
                    ok INTEGER DEFAULT 1,
                    hits INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    category TEXT DEFAULT 'general',
                    topic TEXT DEFAULT 'general',
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    source_type TEXT DEFAULT 'manual',
                    source_ref TEXT DEFAULT '',
                    source_url TEXT DEFAULT '',
                    retrieved_at TEXT DEFAULT '',
                    verified INTEGER DEFAULT 0,
                    confidence REAL DEFAULT 0.85,
                    metadata_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_knowledge_kind ON knowledge_entries(kind);
                CREATE INDEX IF NOT EXISTS idx_knowledge_hash ON knowledge_entries(content_hash);
                CREATE TABLE IF NOT EXISTS corrections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT DEFAULT 'default',
                    topic TEXT DEFAULT 'general',
                    incorrect_claim TEXT DEFAULT '',
                    correction_text TEXT NOT NULL,
                    context_prompt TEXT DEFAULT '',
                    verified_status TEXT DEFAULT 'unverified_user_claim',
                    knowledge_id INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS learning_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    status TEXT DEFAULT 'ok',
                    source_ref TEXT DEFAULT '',
                    summary TEXT NOT NULL,
                    error_message TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(messages)").fetchall()]
            if "session_id" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN session_id TEXT DEFAULT 'default'")
            if "attachments_json" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN attachments_json TEXT DEFAULT '[]'")
            if "provider" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN provider TEXT DEFAULT ''")
            if "model" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN model TEXT DEFAULT ''")
            if "topics" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN topics TEXT DEFAULT ''")
            if "is_decision" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN is_decision INTEGER DEFAULT 0")
            if "is_instruction" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN is_instruction INTEGER DEFAULT 0")
            if "completion_status" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN completion_status TEXT DEFAULT 'completed'")
            session_cols = [r["name"] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
            if "summary" not in session_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN summary TEXT DEFAULT ''")
            if "topics" not in session_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN topics TEXT DEFAULT ''")
            if "project_name" not in session_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN project_name TEXT DEFAULT ''")
            if "summary_msg_count" not in session_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN summary_msg_count INTEGER DEFAULT 0")
            if "pinned" not in session_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN pinned INTEGER DEFAULT 0")
            if "last_provider" not in session_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN last_provider TEXT DEFAULT ''")
            if "last_model" not in session_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN last_model TEXT DEFAULT ''")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS archive_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO archive_settings (key, value, updated_at) VALUES ('retention_days', '0', ?)",
                (_utc_now(),),
            )
            # Optional FTS5 full-text search index synced in Python (graceful fallback if unavailable)
            self._has_fts5 = False
            try:
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(content, topics, session_id UNINDEXED, content='messages', content_rowid='id')"
                )
                fts_cnt = int(conn.execute("SELECT COUNT(*) FROM messages_fts").fetchone()[0])
                msg_cnt = int(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
                if msg_cnt > 0 and fts_cnt == 0:
                    conn.execute(
                        "INSERT INTO messages_fts(rowid, content, topics, session_id) SELECT id, content, coalesce(topics, ''), coalesce(session_id, 'default') FROM messages"
                    )
                self._has_fts5 = True
            except sqlite3.OperationalError:
                self._has_fts5 = False
            sub_cols = [r["name"] for r in conn.execute("PRAGMA table_info(subconscious_memories)").fetchall()]
            if "project_name" not in sub_cols:
                conn.execute("ALTER TABLE subconscious_memories ADD COLUMN project_name TEXT DEFAULT ''")
            if "source_session_id" not in sub_cols:
                conn.execute("ALTER TABLE subconscious_memories ADD COLUMN source_session_id TEXT DEFAULT ''")
            if "importance" not in sub_cols:
                conn.execute("ALTER TABLE subconscious_memories ADD COLUMN importance REAL DEFAULT 0.8")
            if "pinned" not in sub_cols:
                conn.execute("ALTER TABLE subconscious_memories ADD COLUMN pinned INTEGER DEFAULT 0")
            now = _utc_now()
            conn.execute(
                "INSERT OR IGNORE INTO sessions (id, title, created_at, updated_at) VALUES ('default', 'General Butler', ?, ?)",
                (now, now),
            )

    # --- Projects ---
    def register_project(
        self, name: str, path: str, description: str = "", stack: str = ""
    ) -> dict[str, Any]:
        raw_path = str(path).strip()
        if not raw_path:
            return {}
        resolved = str(Path(raw_path).expanduser().resolve())
        clean_name = name.strip() or Path(resolved).name
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (name, path, description, stack, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    path = excluded.path,
                    description = CASE WHEN excluded.description != '' THEN excluded.description ELSE projects.description END,
                    stack = CASE WHEN excluded.stack != '' THEN excluded.stack ELSE projects.stack END,
                    updated_at = excluded.updated_at
                """,
                (clean_name, resolved, description.strip(), stack.strip(), _utc_now()),
            )
        return self.get_project(clean_name) or {}

    def get_project(self, name: str) -> dict[str, Any] | None:
        clean = name.strip()
        if not clean:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE lower(name) = lower(?)", (clean,)
            ).fetchone()
            return dict(row) if row else None

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Tasks ---
    def add_task(
        self, title: str, project_name: str = "", priority: str = "normal"
    ) -> dict[str, Any]:
        clean_title = ("" if title is None else str(title)).strip()
        if not clean_title:
            return {}
        clean_proj = project_name.strip()
        with self._connect() as conn:
            dup = conn.execute(
                "SELECT * FROM tasks WHERE status = 'pending' AND lower(title) = lower(?) AND lower(project_name) = lower(?) LIMIT 1",
                (clean_title, clean_proj),
            ).fetchone()
            if dup:
                out = dict(dup)
                out["duplicate"] = True
                return out
            cur = conn.execute(
                "INSERT INTO tasks (title, project_name, priority, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
                (clean_title, clean_proj, priority.strip(), _utc_now()),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
            out = dict(row) if row else {}
            if out:
                out["duplicate"] = False
            return out

    def list_tasks(
        self, status: str = "pending", project_name: str = ""
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM tasks WHERE 1=1"
        params: list[Any] = []
        if status and status != "all":
            query += " AND status = ?"
            params.append(status)
        if project_name:
            query += " AND lower(project_name) = lower(?)"
            params.append(project_name.strip())
        query += " ORDER BY id DESC LIMIT 50"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def complete_task(self, task_ref: str) -> dict[str, Any] | None:
        if not task_ref or not isinstance(task_ref, str):
            return None
        ref = task_ref.strip().lstrip("#").strip()
        if not ref:
            return None
        with self._connect() as conn:
            if ref.isdigit():
                row = conn.execute("SELECT * FROM tasks WHERE id = ?", (int(ref),)).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM tasks WHERE status = 'pending' AND lower(title) LIKE lower(?) ORDER BY id DESC LIMIT 1",
                    (f"%{ref}%",),
                ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ?",
                (_utc_now(), row["id"]),
            )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (row["id"],)).fetchone()
            return dict(updated) if updated else None

    @staticmethod
    def _escape_like(val: str) -> str:
        return val.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    # --- Notes / Long-term memory ---
    def add_note(
        self, content: str, key: str = "", project_name: str = ""
    ) -> dict[str, Any]:
        import re

        clean_content = ("" if content is None else str(content)).strip()
        if not clean_content:
            return {}
        clean_proj = project_name.strip()
        kv_m = re.match(r"^(?:my\s+)?([a-z0-9 _-]{2,32})\s+is\s+.+$", clean_content.lower())
        eff_key = key.strip() or (kv_m.group(1).strip() if kv_m else "")
        with self._connect() as conn:
            if eff_key:
                conn.execute("DELETE FROM notes WHERE lower(key) = lower(?)", (eff_key,))
                if kv_m:
                    esc_k = self._escape_like(eff_key.lower())
                    conn.execute(
                        "DELETE FROM notes WHERE lower(content) LIKE ? ESCAPE '\\' OR lower(content) LIKE ? ESCAPE '\\'",
                        (f"my {esc_k} is %", f"{esc_k} is %"),
                    )
            conn.execute(
                "DELETE FROM notes WHERE lower(content) = lower(?) AND lower(project_name) = lower(?)",
                (clean_content, clean_proj),
            )
            cur = conn.execute(
                "INSERT INTO notes (key, content, project_name, created_at) VALUES (?, ?, ?, ?)",
                (eff_key, clean_content, clean_proj, _utc_now()),
            )
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def search_notes(self, query: str = "", limit: int = 15) -> list[dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        q = query.strip()
        with self._connect() as conn:
            if not q:
                rows = conn.execute(
                    "SELECT * FROM notes ORDER BY id DESC LIMIT ?", (safe_limit,)
                ).fetchall()
            else:
                esc_q = self._escape_like(q.lower())
                rows = conn.execute(
                    "SELECT * FROM notes WHERE lower(content) LIKE ? ESCAPE '\\' OR lower(key) LIKE ? ESCAPE '\\' OR lower(project_name) LIKE ? ESCAPE '\\' ORDER BY id DESC LIMIT ?",
                    (f"%{esc_q}%", f"%{esc_q}%", f"%{esc_q}%", safe_limit),
                ).fetchall()
            return [dict(r) for r in rows]

    # --- Conversation Sessions & History ---
    def create_session(self, title: str = "New Chat") -> dict[str, Any]:
        import uuid

        sid = str(uuid.uuid4())[:8]
        now = _utc_now()
        clean = title.strip()[:60] or "New Chat"
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (sid, clean, now, now),
            )
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
            return dict(row) if row else {"id": sid, "title": clean}

    def list_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY pinned DESC, updated_at DESC LIMIT ?", (safe_limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def rename_session(self, session_id: str, new_title: str) -> bool:
        """Rename a conversation session cleanly."""
        sid = (session_id or "").strip()
        clean = (new_title or "").strip()[:60]
        if not sid or not clean:
            return False
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (clean, now, sid),
            )
            return bool(cur.rowcount)

    def set_session_pinned(self, session_id: str, pinned: bool) -> bool:
        """Pin or unpin a conversation so it stays above recent sessions."""
        sid = (session_id or "").strip()
        if not sid:
            return False
        with self._connect() as conn:
            cur = conn.execute("UPDATE sessions SET pinned = ? WHERE id = ?", (int(bool(pinned)), sid))
            return bool(cur.rowcount)

    def delete_session(self, session_id: str) -> bool:
        """Delete a non-default conversation session and its messages (user-controlled)."""
        sid = (session_id or "").strip()
        if not sid or sid == "default":
            return False
        with self._connect() as conn:
            if getattr(self, "_has_fts5", False):
                try:
                    conn.execute(
                        "INSERT INTO messages_fts(messages_fts, rowid, content, topics, session_id) SELECT 'delete', id, content, coalesce(topics, ''), coalesce(session_id, 'default') FROM messages WHERE coalesce(session_id, 'default') = ?",
                        (sid,),
                    )
                except sqlite3.OperationalError:
                    pass
            conn.execute("DELETE FROM messages WHERE coalesce(session_id, 'default') = ?", (sid,))
            cur = conn.execute("DELETE FROM sessions WHERE id = ?", (sid,))
            return bool(cur.rowcount)

    def delete_message(self, message_id: int) -> bool:
        """Delete a single archived message by ID (user-controlled)."""
        mid = int(message_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, content, coalesce(topics, '') AS topics, coalesce(session_id, 'default') AS session_id FROM messages WHERE id = ?",
                (mid,),
            ).fetchone()
            if not row:
                return False
            if getattr(self, "_has_fts5", False):
                try:
                    conn.execute(
                        "INSERT INTO messages_fts(messages_fts, rowid, content, topics, session_id) VALUES ('delete', ?, ?, ?, ?)",
                        (mid, row["content"], row["topics"], row["session_id"]),
                    )
                except sqlite3.OperationalError:
                    pass
            cur = conn.execute("DELETE FROM messages WHERE id = ?", (mid,))
            return bool(cur.rowcount)

    def log_message(
        self,
        role: str,
        content: str,
        session_id: str = "default",
        *,
        attachments: list[Any] | None = None,
        provider: str = "",
        model: str = "",
        topics: str = "",
        completion_status: str = "completed",
        project_name: str = "",
    ) -> int:
        now = _utc_now()
        sid = session_id.strip() or "default"
        full_content = str(content or "")[:MAX_STORED_MESSAGE_CHARS]
        topic_str = (topics or "").strip()[:240] or ", ".join(extract_message_topics(full_content))
        is_dec, is_ins = detect_message_flags(role, full_content)
        att_json = json.dumps(attachments or [], ensure_ascii=False)
        clean_prov = str(provider or "").strip()[:60]
        clean_model = str(model or "").strip()[:120]
        clean_status = str(completion_status or "completed").strip()[:40]
        clean_proj = str(project_name or "").strip()[:120]
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (sid, "General Butler" if sid == "default" else full_content[:40].replace("\n", " "), now, now),
            )
            conn.execute(
                """
                UPDATE sessions
                SET updated_at = ?,
                    last_provider = CASE WHEN ? != '' THEN ? ELSE last_provider END,
                    last_model = CASE WHEN ? != '' THEN ? ELSE last_model END,
                    project_name = CASE WHEN ? != '' AND coalesce(project_name, '') = '' THEN ? ELSE project_name END,
                    topics = CASE WHEN coalesce(topics, '') = '' AND ? != '' THEN ? ELSE topics END
                WHERE id = ?
                """,
                (now, clean_prov, clean_prov, clean_model, clean_model, clean_proj, clean_proj, topic_str, topic_str, sid),
            )
            cur = conn.execute(
                """
                INSERT INTO messages
                (session_id, role, content, attachments_json, provider, model, topics, is_decision, is_instruction, completion_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sid, role, full_content, att_json, clean_prov, clean_model, topic_str, int(is_dec), int(is_ins), clean_status, now),
            )
            rowid = int(cur.lastrowid or 0)
            if getattr(self, "_has_fts5", False) and rowid > 0:
                try:
                    conn.execute(
                        "INSERT INTO messages_fts(rowid, content, topics, session_id) VALUES (?, ?, ?, ?)",
                        (rowid, full_content, topic_str, sid),
                    )
                except sqlite3.OperationalError:
                    pass
            return rowid

    def recent_messages_full(self, limit: int = 20, session_id: str = "default") -> list[dict[str, Any]]:
        """Return recent messages with full archival metadata (id, attachments, provider, model, topics, flags)."""
        safe_limit = max(1, min(500, int(limit)))
        sid = session_id.strip() or "default"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, role, content, coalesce(attachments_json, '[]') AS attachments_json,
                       coalesce(provider, '') AS provider, coalesce(model, '') AS model,
                       coalesce(topics, '') AS topics, coalesce(is_decision, 0) AS is_decision,
                       coalesce(is_instruction, 0) AS is_instruction,
                       coalesce(completion_status, 'completed') AS completion_status, created_at
                FROM messages
                WHERE coalesce(session_id, 'default') = ?
                ORDER BY id DESC LIMIT ?
                """,
                (sid, safe_limit),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in reversed(rows):
            d = dict(r)
            try:
                d["attachments"] = json.loads(d.pop("attachments_json", "[]") or "[]")
            except ValueError:
                d["attachments"] = []
            out.append(d)
        return out

    def recent_messages(self, limit: int = 12, session_id: str = "default") -> list[dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        sid = session_id.strip() or "default"
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, created_at FROM messages WHERE coalesce(session_id, 'default') = ? ORDER BY id DESC LIMIT ?",
                (sid, safe_limit),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def search_sessions(self, query: str = "", limit: int = 30) -> list[dict[str, Any]]:
        """Filter sessions by title or message content (newest updated first)."""
        clean = query.strip()
        if not clean:
            return self.list_sessions(limit=limit)
        safe_limit = max(1, min(200, int(limit)))
        esc_q = self._escape_like(clean.lower())
        pat = f"%{esc_q}%"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT s.*
                FROM sessions s
                LEFT JOIN messages m ON coalesce(m.session_id, 'default') = s.id
                WHERE lower(s.title) LIKE ? ESCAPE '\\'
                   OR lower(coalesce(m.content, '')) LIKE ? ESCAPE '\\'
                ORDER BY s.pinned DESC, s.updated_at DESC
                LIMIT ?
                """,
                (pat, pat, safe_limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def pop_last_exchange(self, session_id: str = "default") -> str | None:
        """Delete the latest user turn (and any assistant reply after it) and return the user prompt."""
        sid = session_id.strip() or "default"
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, content FROM messages WHERE coalesce(session_id, 'default') = ? AND role = 'user' ORDER BY id DESC LIMIT 1",
                (sid,),
            ).fetchone()
            if not row:
                return None
            uid = int(row["id"])
            prompt = str(row["content"])
            if getattr(self, "_has_fts5", False):
                try:
                    conn.execute(
                        "INSERT INTO messages_fts(messages_fts, rowid, content, topics, session_id) SELECT 'delete', id, content, coalesce(topics, ''), coalesce(session_id, 'default') FROM messages WHERE coalesce(session_id, 'default') = ? AND id >= ?",
                        (sid, uid),
                    )
                except sqlite3.OperationalError:
                    pass
            conn.execute(
                "DELETE FROM messages WHERE coalesce(session_id, 'default') = ? AND id >= ?",
                (sid, uid),
            )
            return prompt

    def export_session_markdown(self, session_id: str = "default", limit: int = 500) -> str:
        """Render a conversation session to clean Markdown for export."""
        sid = session_id.strip() or "default"
        with self._connect() as conn:
            srow = conn.execute("SELECT title, updated_at FROM sessions WHERE id = ?", (sid,)).fetchone()
        title = str(srow["title"]) if srow and srow["title"] else ("General Butler" if sid == "default" else sid)
        msgs = self.recent_messages(limit=limit, session_id=sid)
        lines = [f"# ULTRON Session: {title}", f"_Session ID: `{sid}`_ | _Messages: {len(msgs)}_", ""]
        for m in msgs:
            role_label = "YOU" if m.get("role") == "user" else "ULTRON"
            ts = str(m.get("created_at") or "").strip()
            header = f"### {role_label}" + (f" ({ts})" if ts else "")
            lines.append(header)
            lines.append(str(m.get("content") or "").strip())
            lines.append("")
        return "\n".join(lines).strip() + "\n"

    # --- Schedules & Reminders ---
    def add_schedule(
        self,
        name: str,
        prompt: str,
        delay_sec: int = 0,
        interval_sec: int = 0,
        run_at_iso: str = "",
    ) -> dict[str, Any]:
        clean_prompt = prompt.strip()
        if not clean_prompt:
            return {}
        now_dt = datetime.now(timezone.utc)
        if run_at_iso.strip():
            try:
                due_dt = datetime.fromisoformat(run_at_iso.strip())
            except ValueError:
                return {}
            if due_dt.tzinfo is None:
                due_dt = due_dt.replace(tzinfo=timezone.utc)
        else:
            raw_off = delay_sec if delay_sec > 0 else interval_sec
            offset = max(1, min(3650 * 86400, int(raw_off)))
            due_dt = now_dt + timedelta(seconds=offset)
        due_str = due_dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        now_str = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO schedules (name, prompt, run_at, interval_sec, enabled, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                (name.strip()[:80] or "Reminder", clean_prompt, due_str, max(0, int(interval_sec)), now_str),
            )
            row = conn.execute("SELECT * FROM schedules WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def list_schedules(self, include_disabled: bool = False) -> list[dict[str, Any]]:
        q = "SELECT * FROM schedules" if include_disabled else "SELECT * FROM schedules WHERE enabled = 1"
        q += " ORDER BY id DESC LIMIT 40"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(q).fetchall()]

    def due_schedules(self) -> list[dict[str, Any]]:
        now_str = _utc_now()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM schedules WHERE enabled = 1 AND run_at <= ? ORDER BY id ASC",
                (now_str,),
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_schedule_ran(self, schedule_id: int) -> None:
        now_dt = datetime.now(timezone.utc)
        now_str = _utc_now()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM schedules WHERE id = ?", (int(schedule_id),)).fetchone()
            if not row:
                return
            interval = int(row["interval_sec"] or 0)
            if interval > 0:
                next_dt = (now_dt + timedelta(seconds=interval)).strftime("%Y-%m-%d %H:%M:%S UTC")
                conn.execute(
                    "UPDATE schedules SET run_at = ?, last_run_at = ? WHERE id = ?",
                    (next_dt, now_str, int(schedule_id)),
                )
            else:
                conn.execute(
                    "UPDATE schedules SET enabled = 0, last_run_at = ? WHERE id = ?",
                    (now_str, int(schedule_id)),
                )

    def delete_schedule(self, schedule_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM schedules WHERE id = ?", (int(schedule_id),))
            return cur.rowcount > 0

    # --- Action Audit & Undo History ---
    def log_action(
        self,
        action_type: str,
        summary: str,
        undo_kind: str = "",
        undo_payload: dict[str, Any] | list[Any] | None = None,
    ) -> dict[str, Any]:
        payload_str = json.dumps(undo_payload if undo_payload is not None else {})
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO action_audit (action_type, summary, undo_kind, undo_payload, undone, created_at) VALUES (?, ?, ?, ?, 0, ?)",
                (action_type, summary.strip()[:240], undo_kind.strip(), payload_str, _utc_now()),
            )
            row = conn.execute("SELECT * FROM action_audit WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def list_audit(self, limit: int = 15) -> list[dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        with self._connect() as conn:
            return [
                dict(r)
                for r in conn.execute("SELECT * FROM action_audit ORDER BY id DESC LIMIT ?", (safe_limit,)).fetchall()
            ]

    def latest_undoable_action(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM action_audit WHERE undone = 0 AND undo_kind != '' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            try:
                item["payload"] = json.loads(item.get("undo_payload") or "{}")
            except ValueError:
                item["payload"] = {}
            return item

    def mark_undone(self, action_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE action_audit SET undone = 1 WHERE id = ?", (int(action_id),))

    def list_undoable_actions(self, limit: int = 20, include_undone: bool = False) -> list[dict[str, Any]]:
        """List recent reversible actions with parsed undo payloads for timeline inspection."""
        safe_lim = max(1, min(200, int(limit or 20)))
        sql = (
            "SELECT * FROM action_audit WHERE undo_kind != '' ORDER BY id DESC LIMIT ?"
            if include_undone
            else "SELECT * FROM action_audit WHERE undone = 0 AND undo_kind != '' ORDER BY id DESC LIMIT ?"
        )
        items: list[dict[str, Any]] = []
        with self._connect() as conn:
            for r in conn.execute(sql, (safe_lim,)).fetchall():
                it = dict(r)
                try:
                    it["payload"] = json.loads(it.get("undo_payload") or "{}")
                except ValueError:
                    it["payload"] = {}
                items.append(it)
        return items

    def get_action_by_id(self, action_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM action_audit WHERE id = ?", (int(action_id),)).fetchone()
            if not row:
                return None
            it = dict(row)
            try:
                it["payload"] = json.loads(it.get("undo_payload") or "{}")
            except ValueError:
                it["payload"] = {}
            return it

    def list_memories_filtered(self, *, pinned_only: bool = False, topic: str = "", limit: int = 50) -> list[dict[str, Any]]:
        safe_lim = max(1, min(300, int(limit or 50)))
        clauses: list[str] = []
        params: list[Any] = []
        if pinned_only:
            clauses.append("COALESCE(pinned, 0) = 1")
        if (topic or "").strip():
            clauses.append("lower(topic) = lower(?)")
            params.append(topic.strip())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(safe_lim)
        with self._connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM subconscious_memories {where} ORDER BY COALESCE(pinned, 0) DESC, updated_at DESC, id DESC LIMIT ?",
                    tuple(params),
                ).fetchall()
            ]

    def edit_memory(
        self,
        mem_id: int,
        *,
        fact: str | None = None,
        topic: str | None = None,
        confidence: float | None = None,
    ) -> dict[str, Any]:
        """Edit an existing memory while blocking literal credentials."""
        from ultron.core.safety import has_literal_secret

        updates: list[str] = []
        params: list[Any] = []
        if fact is not None:
            clean_f = str(fact).strip()[:500]
            if not clean_f:
                return {"ok": False, "error": "Memory fact cannot be empty."}
            if has_literal_secret(clean_f):
                return {"ok": False, "error": "Refusing to store literal secret or credential in memory."}
            updates.append("fact = ?")
            params.append(clean_f)
        if topic is not None:
            clean_t = str(topic).strip()[:80]
            if clean_t:
                updates.append("topic = ?")
                params.append(clean_t)
        if confidence is not None:
            updates.append("confidence = ?")
            params.append(max(0.0, min(1.0, float(confidence))))
        if not updates:
            return {"ok": False, "error": "No fields provided to update."}
        updates.append("updated_at = ?")
        params.append(_utc_now())
        params.append(int(mem_id))
        with self._connect() as conn:
            cur = conn.execute(f"UPDATE subconscious_memories SET {', '.join(updates)} WHERE id = ?", tuple(params))
            if cur.rowcount <= 0:
                return {"ok": False, "error": f"Memory #{mem_id} not found."}
            row = conn.execute("SELECT * FROM subconscious_memories WHERE id = ?", (int(mem_id),)).fetchone()
            return {"ok": True, "memory": dict(row) if row else {}}

    def pin_memory(self, mem_id: int, pinned: bool = True) -> dict[str, Any]:
        """Pin or unpin a memory so pruning never removes it."""
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE subconscious_memories SET pinned = ?, updated_at = ? WHERE id = ?",
                (1 if pinned else 0, _utc_now(), int(mem_id)),
            )
            if cur.rowcount <= 0:
                return {"ok": False, "error": f"Memory #{mem_id} not found."}
            row = conn.execute("SELECT * FROM subconscious_memories WHERE id = ?", (int(mem_id),)).fetchone()
            return {"ok": True, "memory": dict(row) if row else {}}

    def prune_stale_memories(
        self,
        *,
        max_age_days: int = 60,
        max_confidence: float = 0.45,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Prune only old, unpinned, low-confidence auto-extracted memories (never pinned, corrections, or messages)."""
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, int(max_age_days)))
        candidates: list[dict[str, Any]] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM subconscious_memories WHERE COALESCE(pinned, 0) = 0 AND confidence <= ?",
                (float(max_confidence),),
            ).fetchall()
            for r in rows:
                d = dict(r)
                if str(d.get("kind") or "").lower() in {"correction", "user_correction", "directive"}:
                    continue
                if int(d.get("hits") or 0) >= 3:
                    continue
                raw_ts = str(d.get("updated_at") or "").replace(" UTC", "").strip()
                try:
                    dt = datetime.strptime(raw_ts[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
                if dt < cutoff:
                    candidates.append(d)
            if not dry_run and candidates:
                for c in candidates:
                    conn.execute("DELETE FROM subconscious_memories WHERE id = ? AND COALESCE(pinned, 0) = 0", (int(c["id"]),))
        return {
            "ok": True,
            "dry_run": bool(dry_run),
            "pruned_count": 0 if dry_run else len(candidates),
            "candidate_count": len(candidates),
            "candidates": [{"id": int(c["id"]), "topic": c.get("topic"), "confidence": c.get("confidence")} for c in candidates[:25]],
        }

    # --- Subconscious Memory, Cognitive Feed & Autonomous Goal Runs ---
    def upsert_subconscious_memory(
        self,
        kind: str,
        topic: str,
        fact: str,
        confidence: float = 0.85,
        project_name: str = "",
        source_session_id: str = "",
        importance: float = 0.8,
    ) -> dict[str, Any]:
        """Insert or reinforce a subconscious memory."""
        clean_kind = (kind or "fact").strip()[:40]
        clean_topic = (topic or "general").strip()[:80]
        clean_fact = (fact or "").strip()[:500]
        clean_proj = (project_name or "").strip()[:120]
        clean_sess = (source_session_id or "").strip()[:120]
        if not clean_fact:
            return {}
        import re

        low_fact = clean_fact.lower()
        now = _utc_now()
        with self._connect() as conn:
            # Belief revision: profile name updates supersede old profile names
            if clean_topic.lower() == "profile" and re.search(r"\b(?:my\s+name\s+is|call\s+me)\b", low_fact):
                conn.execute(
                    "DELETE FROM subconscious_memories WHERE lower(topic) = 'profile' AND (lower(fact) LIKE '%my name is%' OR lower(fact) LIKE '%call me%') AND lower(fact) != lower(?)",
                    (clean_fact,),
                )
            # Belief revision: declarative key-value statements ('my editor is Neovim') supersede prior values
            m_kv = re.match(r"^(?:my\s+)([a-z0-9 _-]{2,32})\s+is\s+.+$", low_fact)
            if m_kv:
                kv_key = self._escape_like(m_kv.group(1).strip())
                conn.execute(
                    "DELETE FROM subconscious_memories WHERE (lower(fact) LIKE ? ESCAPE '\\' OR lower(fact) LIKE ? ESCAPE '\\') AND lower(fact) != lower(?)",
                    (f"my {kv_key} is %", f"{kv_key} is %", clean_fact),
                )
            # Belief revision: opposite preferences ('never use X' vs 'i prefer X' / 'always use X')
            if clean_kind.lower() == "preference":
                m_neg = re.search(r"\b(?:never\s+use|i\s+hate|i\s+dislike|don'?t\s+ever)\s+([^,.;!\n]+)", low_fact)
                m_pos = re.search(r"\b(?:i\s+prefer|i\s+like|always\s+use|please\s+always)\s+([^,.;!\n]+)", low_fact)
                if m_neg:
                    target = m_neg.group(1).strip()
                    if len(target) >= 3:
                        conn.execute(
                            "DELETE FROM subconscious_memories WHERE lower(kind) = 'preference' AND lower(topic) = 'style' AND lower(fact) LIKE ?",
                            (f"%{target}%",),
                        )
                elif m_pos and clean_topic.lower() == "style":
                    target = m_pos.group(1).strip()
                    if len(target) >= 3:
                        conn.execute(
                            "DELETE FROM subconscious_memories WHERE lower(kind) = 'preference' AND lower(topic) = 'avoid' AND lower(fact) LIKE ?",
                            (f"%{target}%",),
                        )

            existing = conn.execute(
                "SELECT * FROM subconscious_memories WHERE lower(fact) = lower(?) LIMIT 1",
                (clean_fact,),
            ).fetchone()
            if not existing and " is " in clean_fact.lower():
                prefix = clean_fact.lower().split(" is ", 1)[0].strip() + " is %"
                existing = conn.execute(
                    "SELECT * FROM subconscious_memories WHERE lower(fact) LIKE ? LIMIT 1",
                    (prefix,),
                ).fetchone()
            if existing:
                new_conf = min(1.0, max(float(existing["confidence"]), float(confidence)) + 0.03)
                new_imp = min(1.0, max(float(existing["importance"] or 0.8), float(importance)))
                proj_val = clean_proj or (existing["project_name"] or "")
                sess_val = clean_sess or (existing["source_session_id"] or "")
                conn.execute(
                    """
                    UPDATE subconscious_memories
                    SET fact = ?, hits = hits + 1, confidence = ?, importance = ?, project_name = ?, source_session_id = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (clean_fact, new_conf, new_imp, proj_val, sess_val, now, existing["id"]),
                )
                row = conn.execute("SELECT * FROM subconscious_memories WHERE id = ?", (existing["id"],)).fetchone()
                return dict(row) if row else {}
            cur = conn.execute(
                """
                INSERT INTO subconscious_memories
                (kind, topic, fact, confidence, hits, project_name, source_session_id, importance, created_at, updated_at)
                VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                """,
                (clean_kind, clean_topic, clean_fact, float(confidence), clean_proj, clean_sess, float(importance), now, now),
            )
            row = conn.execute("SELECT * FROM subconscious_memories WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def update_subconscious_memory(
        self,
        mem_id: int,
        fact: str,
        topic: str | None = None,
        project_name: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing subconscious memory in-place."""
        clean_fact = (fact or "").strip()[:500]
        if not clean_fact:
            return {}
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM subconscious_memories WHERE id = ?",
                (int(mem_id),),
            ).fetchone()
            if not existing:
                return {}
            new_topic = (topic.strip()[:80] if topic is not None else existing["topic"])
            new_proj = (project_name.strip()[:120] if project_name is not None else (existing["project_name"] or ""))
            conn.execute(
                "UPDATE subconscious_memories SET fact = ?, topic = ?, project_name = ?, updated_at = ? WHERE id = ?",
                (clean_fact, new_topic, new_proj, now, int(mem_id)),
            )
            row = conn.execute("SELECT * FROM subconscious_memories WHERE id = ?", (int(mem_id),)).fetchone()
            return dict(row) if row else {}

    def recall_subconscious(
        self,
        query: str = "",
        limit: int = 8,
        project_name: str = "",
        cross_project: bool = False,
    ) -> list[dict[str, Any]]:
        if not query or not isinstance(query, str):
            return []
        tokens = [t.lower() for t in query.split() if len(t) >= 3][:8]
        clean_proj = (project_name or "").strip().lower()
        with self._connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM subconscious_memories ORDER BY hits DESC, updated_at DESC LIMIT 120"
                ).fetchall()
            ]
        if clean_proj and not cross_project:
            rows = [
                r
                for r in rows
                if not (r.get("project_name") or "").strip()
                or (r.get("project_name") or "").strip().lower() == clean_proj
            ]
        if not tokens:
            return rows[:limit]
        scored: list[tuple[float, dict[str, Any]]] = []
        for idx, r in enumerate(rows):
            hay = f"{r['topic']} {r['fact']} {r['kind']} {r.get('project_name', '')}".lower()
            overlap = sum(1 for t in tokens if t in hay)
            if overlap == 0:
                continue
            proj_bonus = 0.6 if (clean_proj and (r.get("project_name") or "").strip().lower() == clean_proj) else 0.0
            imp_bonus = float(r.get("importance") or 0.8) * 0.5
            recency_bonus = max(0.0, 0.3 - (idx * 0.01))
            score = (
                overlap * 2.0
                + float(r.get("confidence", 0.5))
                + min(3.0, 0.2 * int(r.get("hits", 1)))
                + proj_bonus
                + imp_bonus
                + recency_bonus
            )
            scored.append((score, r))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [r for s, r in scored[:limit] if s > 0.5]

    def list_subconscious(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM subconscious_memories ORDER BY updated_at DESC, id DESC LIMIT ?", (limit,)
                ).fetchall()
            ]

    def forget_subconscious(self, mem_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM subconscious_memories WHERE id = ?", (int(mem_id),))
            return cur.rowcount > 0

    def forget_subconscious_topic(self, query: str) -> int:
        q = query.strip().lower()
        if not q:
            return 0
        with self._connect() as conn:
            victims = [
                str(r["fact"]).strip().lower()
                for r in conn.execute(
                    "SELECT fact FROM subconscious_memories WHERE lower(topic) LIKE ? OR lower(fact) LIKE ?",
                    (f"%{q}%", f"%{q}%"),
                ).fetchall()
            ]
            cur = conn.execute(
                "DELETE FROM subconscious_memories WHERE lower(topic) LIKE ? OR lower(fact) LIKE ?",
                (f"%{q}%", f"%{q}%"),
            )
            conn.execute("DELETE FROM subconscious_feed WHERE lower(message) LIKE ?", (f"%{q}%",))
            for fact_low in victims:
                if fact_low:
                    conn.execute("DELETE FROM subconscious_feed WHERE lower(message) LIKE ?", (f"%{fact_low}%",))
            return cur.rowcount

    def consolidate_subconscious(self) -> int:
        """Deduplicate normalized redundant subconscious memories, keeping strongest confidence/hits."""
        import re

        with self._connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM subconscious_memories ORDER BY hits DESC, confidence DESC, updated_at DESC, id DESC"
                ).fetchall()
            ]
            seen: dict[str, int] = {}
            to_delete: list[int] = []
            for r in rows:
                norm = re.sub(r"[\s.!?]+$", "", str(r.get("fact", "")).lower()).strip()
                norm = re.sub(r"\s+", " ", norm)
                if not norm:
                    to_delete.append(int(r["id"]))
                    continue
                if norm in seen:
                    to_delete.append(int(r["id"]))
                else:
                    seen[norm] = int(r["id"])
            for mid in to_delete:
                conn.execute("DELETE FROM subconscious_memories WHERE id = ?", (mid,))
            return len(to_delete)

    def log_subconscious_event(self, category: str, message: str) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO subconscious_feed (category, message, created_at) VALUES (?, ?, ?)",
                (category.upper()[:24] or "INSIGHT", message.strip()[:600], now),
            )
            conn.execute(
                "DELETE FROM subconscious_feed WHERE id NOT IN (SELECT id FROM subconscious_feed ORDER BY id DESC LIMIT 120)"
            )

    def list_subconscious_feed(self, limit: int = 25) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM subconscious_feed ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            ]

    def create_goal_run(self, run_id: str, goal: str, plan: list[str] | None = None) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO goal_runs (id, goal, status, plan_json, steps_json, final_reply, created_at, updated_at)
                VALUES (?, ?, 'running', ?, '[]', '', ?, ?)
                """,
                (run_id, goal.strip()[:600], json.dumps(plan or []), now, now),
            )
            row = conn.execute("SELECT * FROM goal_runs WHERE id = ?", (run_id,)).fetchone()
            return dict(row) if row else {}

    def update_goal_run(
        self,
        run_id: str,
        status: str | None = None,
        plan: list[str] | None = None,
        steps: list[dict[str, Any]] | None = None,
        final_reply: str | None = None,
    ) -> None:
        fields = ["updated_at = ?"]
        vals: list[Any] = [_utc_now()]
        if status is not None:
            fields.append("status = ?")
            vals.append(status)
        if plan is not None:
            fields.append("plan_json = ?")
            vals.append(json.dumps(plan))
        if steps is not None:
            fields.append("steps_json = ?")
            vals.append(json.dumps(steps))
        if final_reply is not None:
            fields.append("final_reply = ?")
            vals.append(final_reply[:8000])
        vals.append(run_id)
        with self._connect() as conn:
            cur = conn.execute(f"UPDATE goal_runs SET {', '.join(fields)} WHERE id = ?", vals)
            if cur.rowcount == 0:
                now = _utc_now()
                conn.execute(
                    "INSERT INTO goal_runs (id, goal, status, plan_json, steps_json, final_reply, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        (final_reply or run_id).splitlines()[0][:240],
                        status or "completed",
                        json.dumps(plan or []),
                        json.dumps(steps or []),
                        (final_reply or "")[:8000],
                        now,
                        now,
                    ),
                )

    def list_goal_runs(self, limit: int = 15) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM goal_runs ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                try:
                    d["plan"] = json.loads(d.get("plan_json") or "[]")
                    d["steps"] = json.loads(d.get("steps_json") or "[]")
                except ValueError:
                    d["plan"], d["steps"] = [], []
                out.append(d)
            return out

    # --- Episodic Error-to-Solution Memory ---
    def record_episode(
        self, category: str, signature: str, resolution: str, ok: bool = True
    ) -> dict[str, Any]:
        sig = signature.strip()[:400]
        res_txt = resolution.strip()[:1200]
        if not sig or not res_txt:
            return {}
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM episodic_memory WHERE lower(signature) = lower(?) LIMIT 1", (sig,)
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE episodic_memory SET resolution = ?, ok = ?, hits = hits + 1, updated_at = ? WHERE id = ?",
                    (res_txt, 1 if ok else 0, now, existing["id"]),
                )
                row = conn.execute("SELECT * FROM episodic_memory WHERE id = ?", (existing["id"],)).fetchone()
                return dict(row) if row else {}
            cur = conn.execute(
                """
                INSERT INTO episodic_memory (category, signature, resolution, ok, hits, created_at, updated_at)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                """,
                (category.strip()[:40] or "error", sig, res_txt, 1 if ok else 0, now, now),
            )
            row = conn.execute("SELECT * FROM episodic_memory WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def find_similar_episodes(self, query: str, limit: int = 4) -> list[dict[str, Any]]:
        tokens = [t.lower() for t in query.replace(":", " ").replace("'", " ").split() if len(t) >= 3][:12]
        with self._connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM episodic_memory ORDER BY ok DESC, hits DESC, updated_at DESC LIMIT 100"
                ).fetchall()
            ]
        if not tokens:
            return rows[:limit]
        scored: list[tuple[int, dict[str, Any]]] = []
        for r in rows:
            hay = f"{r['category']} {r['signature']} {r['resolution']}".lower()
            overlap = sum(1 for t in tokens if t in hay)
            if overlap > 0:
                scored.append((overlap, r))
        scored.sort(key=lambda item: (item[0], item[1].get("ok", 0)), reverse=True)
        return [r for _, r in scored[:limit]]

    def recurring_error_episodes(self, min_hits: int = 2, limit: int = 5) -> list[dict[str, Any]]:
        """Return unresolved error episodes that have recurred multiple times."""
        with self._connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM episodic_memory WHERE ok = 0 AND hits >= ? ORDER BY hits DESC, updated_at DESC LIMIT ?",
                    (max(2, int(min_hits)), limit),
                ).fetchall()
            ]

    def update_session_summary(
        self,
        session_id: str,
        summary: str,
        topics: str = "",
        project_name: str = "",
        msg_count: int = 0,
    ) -> None:
        """Persist an automatic summary and topic tags for a conversation session."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET summary = ?, topics = ?, project_name = COALESCE(NULLIF(?, ''), project_name),
                    summary_msg_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    (summary or "").strip()[:1500],
                    (topics or "").strip()[:240],
                    (project_name or "").strip()[:120],
                    int(msg_count),
                    _utc_now(),
                    session_id,
                ),
            )

    def get_session_meta(self, session_id: str) -> dict[str, Any]:
        """Return session metadata including summary, topics, project_name, and message count."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not row:
                return {}
            data = dict(row)
            cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM messages WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            data["message_count"] = int(cnt["c"]) if cnt else 0
            return data

    def search_conversations_advanced(
        self,
        query: str = "",
        days: int | None = None,
        project_name: str = "",
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Search past conversations by keyword, topic, project, and/or recency window (days)."""
        clean_q = (query or "").strip()
        clean_proj = (project_name or "").strip()
        clauses: list[str] = []
        params: list[Any] = []
        if days is not None and int(days) > 0:
            clauses.append("m.created_at >= datetime('now', ?)")
            params.append(f"-{int(days)} days")
        if clean_proj:
            clauses.append("lower(COALESCE(s.project_name, '')) = lower(?)")
            params.append(clean_proj)
        if clean_q:
            like = f"%{clean_q}%"
            clauses.append(
                "(m.content LIKE ? OR s.title LIKE ? OR COALESCE(s.summary, '') LIKE ? OR COALESCE(s.topics, '') LIKE ?)"
            )
            params.extend([like, like, like, like])
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"""
            SELECT s.id AS session_id, s.title, s.summary, s.topics, s.project_name,
                   s.created_at AS session_created_at, s.updated_at AS session_updated_at,
                   m.content AS matched_content, m.role AS matched_role, m.created_at AS matched_at
            FROM sessions s
            LEFT JOIN messages m ON m.session_id = s.id
            {where_sql}
            ORDER BY COALESCE(m.created_at, s.updated_at) DESC
            LIMIT ?
        """
        params.append(max(1, min(50, int(limit) * 3)))
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        for r in rows:
            sid = r["session_id"]
            if sid in seen:
                continue
            seen.add(sid)
            results.append(r)
            if len(results) >= limit:
                break
        return results

    def search_messages_hybrid(
        self,
        query: str = "",
        *,
        days: int | None = None,
        date_from: str = "",
        date_to: str = "",
        project_name: str = "",
        topic: str = "",
        role: str = "",
        exclude_session_id: str = "",
        decisions_only: bool = False,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """Hybrid FTS5 + semantic concept/TF-IDF search across the permanent conversation archive."""
        clean_q = (query or "").strip()
        eff_days = days if (days is not None and int(days) > 0) else parse_temporal_filter_days(clean_q)
        clauses: list[str] = []
        params: list[Any] = []
        if eff_days is not None and int(eff_days) > 0:
            clauses.append("m.created_at >= datetime('now', ?)")
            params.append(f"-{int(eff_days)} days")
        if date_from.strip():
            clauses.append("m.created_at >= ?")
            params.append(date_from.strip())
        if date_to.strip():
            clauses.append("m.created_at <= ?")
            params.append(date_to.strip())
        if project_name.strip():
            clauses.append("lower(coalesce(s.project_name, '')) = lower(?)")
            params.append(project_name.strip())
        if role.strip():
            clauses.append("lower(m.role) = lower(?)")
            params.append(role.strip())
        if exclude_session_id.strip():
            clauses.append("coalesce(m.session_id, 'default') != ?")
            params.append(exclude_session_id.strip())
        if decisions_only:
            clauses.append("(coalesce(m.is_decision, 0) = 1 OR coalesce(m.is_instruction, 0) = 1)")

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        base_sql = f"""
            SELECT m.id, coalesce(m.session_id, 'default') AS session_id, m.role, m.content,
                   coalesce(m.topics, '') AS topics, coalesce(m.provider, '') AS provider,
                   coalesce(m.model, '') AS model, coalesce(m.attachments_json, '[]') AS attachments_json,
                   coalesce(m.is_decision, 0) AS is_decision, coalesce(m.is_instruction, 0) AS is_instruction,
                   coalesce(m.completion_status, 'completed') AS completion_status, m.created_at,
                   coalesce(s.title, '') AS title, coalesce(s.summary, '') AS summary,
                   coalesce(s.topics, '') AS session_topics, coalesce(s.project_name, '') AS project_name
            FROM messages m
            LEFT JOIN sessions s ON s.id = coalesce(m.session_id, 'default')
            {where_sql}
            ORDER BY m.id DESC
            LIMIT 250
        """
        fts_ids: set[int] = set()
        if clean_q and getattr(self, "_has_fts5", False):
            fq = safe_fts_query(clean_q)
            if fq:
                try:
                    with self._connect() as conn:
                        fts_rows = conn.execute(
                            "SELECT rowid FROM messages_fts WHERE messages_fts MATCH ? LIMIT 60",
                            (fq,),
                        ).fetchall()
                        fts_ids = {int(r[0]) for r in fts_rows}
                except sqlite3.OperationalError:
                    fts_ids = set()

        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(base_sql, params).fetchall()]
            if fts_ids:
                seen_ids = {int(r["id"]) for r in rows}
                missing = [fid for fid in fts_ids if fid not in seen_ids][:40]
                if missing:
                    ph = ",".join("?" for _ in missing)
                    extra = conn.execute(
                        f"""
                        SELECT m.id, coalesce(m.session_id, 'default') AS session_id, m.role, m.content,
                               coalesce(m.topics, '') AS topics, coalesce(m.provider, '') AS provider,
                               coalesce(m.model, '') AS model, coalesce(m.attachments_json, '[]') AS attachments_json,
                               coalesce(m.is_decision, 0) AS is_decision, coalesce(m.is_instruction, 0) AS is_instruction,
                               coalesce(m.completion_status, 'completed') AS completion_status, m.created_at,
                               coalesce(s.title, '') AS title, coalesce(s.summary, '') AS summary,
                               coalesce(s.topics, '') AS session_topics, coalesce(s.project_name, '') AS project_name
                        FROM messages m
                        LEFT JOIN sessions s ON s.id = coalesce(m.session_id, 'default')
                        WHERE m.id IN ({ph})
                        """,
                        missing,
                    ).fetchall()
                    for er in extra:
                        ed = dict(er)
                        if exclude_session_id.strip() and ed["session_id"] == exclude_session_id.strip():
                            continue
                        if project_name.strip() and ed["project_name"].lower() != project_name.strip().lower():
                            continue
                        rows.append(ed)

        for r in rows:
            r["_fts_match"] = int(r["id"]) in fts_ids
            try:
                r["attachments"] = json.loads(r.pop("attachments_json", "[]") or "[]")
            except ValueError:
                r["attachments"] = []
        ranked = score_archive_candidates(
            clean_q,
            rows,
            topic_filter=topic,
            project_filter=project_name,
            limit=max(1, min(30, int(limit))),
        )
        return ranked

    def reconstruct_conversation_context(
        self,
        query: str,
        *,
        current_session_id: str = "",
        project_name: str = "",
        max_sessions: int = 2,
        max_msgs_per_session: int = 4,
        max_chars: int = 2000,
    ) -> dict[str, Any]:
        """Find relevant prior conversations and pull original messages around each match."""
        hits = self.search_messages_hybrid(
            query,
            project_name=project_name,
            exclude_session_id=current_session_id,
            limit=12,
        )
        if not hits and project_name:
            hits = self.search_messages_hybrid(
                query,
                exclude_session_id=current_session_id,
                limit=12,
            )
        if not hits:
            return {"sessions": [], "context_text": "", "total_messages": 0}

        picked_sessions: list[str] = []
        anchor_by_sess: dict[str, dict[str, Any]] = {}
        for h in hits:
            sid = str(h.get("session_id") or "default")
            if sid not in anchor_by_sess:
                picked_sessions.append(sid)
                anchor_by_sess[sid] = h
            if len(picked_sessions) >= max(1, max_sessions):
                break

        reconstructed: list[dict[str, Any]] = []
        blocks: list[str] = []
        total_msgs = 0
        used_chars = 0
        half_win = max(1, max_msgs_per_session // 2)

        with self._connect() as conn:
            for sid in picked_sessions:
                anchor = anchor_by_sess[sid]
                anchor_id = int(anchor["id"])
                srow = conn.execute("SELECT id, title, updated_at, coalesce(project_name, '') AS project_name, coalesce(topics, '') AS topics FROM sessions WHERE id = ?", (sid,)).fetchone()
                title = str(srow["title"]) if srow and srow["title"] else sid
                updated = str(srow["updated_at"]) if srow else str(anchor.get("created_at") or "")
                window_rows = conn.execute(
                    """
                    SELECT id, role, content, created_at, coalesce(is_decision, 0) AS is_decision,
                           coalesce(is_instruction, 0) AS is_instruction
                    FROM messages
                    WHERE coalesce(session_id, 'default') = ?
                      AND id BETWEEN ? AND ?
                    ORDER BY id ASC
                    LIMIT ?
                    """,
                    (sid, max(1, anchor_id - half_win), anchor_id + half_win + 1, max_msgs_per_session),
                ).fetchall()
                msgs = [dict(r) for r in window_rows]
                if not msgs:
                    continue
                total_msgs += len(msgs)
                reconstructed.append({"session_id": sid, "title": title, "updated_at": updated, "messages": msgs})
                lines = [f"[Past Conversation: \"{title}\" | session `{sid}` | updated {updated}]"]
                for m in msgs:
                    role_tag = "User" if m["role"] == "user" else "ULTRON"
                    flag = " (decision)" if m.get("is_decision") else (" (instruction)" if m.get("is_instruction") else "")
                    snippet = str(m["content"] or "").strip().replace("\n", " ")[:320]
                    lines.append(f"  - [{m['created_at']}] {role_tag}{flag}: {snippet}")
                block = "\n".join(lines)
                if used_chars + len(block) > max_chars and blocks:
                    break
                blocks.append(block)
                used_chars += len(block)

        text = ""
        if blocks:
            text = (
                "Relevant Past Conversations (from permanent archive; prefer newer dates if older decisions changed):\n"
                + "\n".join(blocks)
            )
        return {"sessions": reconstructed, "context_text": text, "total_messages": total_msgs}

    def export_full_archive(
        self,
        fmt: str = "json",
        dest_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Export the complete permanent conversation archive (sessions, messages, memories, projects) to JSON or Markdown."""
        export_fmt = "markdown" if (fmt or "").strip().lower() in {"md", "markdown"} else "json"
        if dest_path is None:
            export_dir = self.db_path.parent / "exports"
            export_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            ext = "md" if export_fmt == "markdown" else "json"
            target = export_dir / f"ultron_archive_{stamp}.{ext}"
        else:
            target = Path(dest_path)
            target.parent.mkdir(parents=True, exist_ok=True)

        with self._connect() as conn:
            sessions = [dict(r) for r in conn.execute("SELECT * FROM sessions ORDER BY updated_at DESC").fetchall()]
            messages = [dict(r) for r in conn.execute("SELECT * FROM messages ORDER BY id ASC").fetchall()]
            mems = [dict(r) for r in conn.execute("SELECT * FROM subconscious_memories ORDER BY id ASC").fetchall()]
            projects = [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY name ASC").fetchall()]
            knowledge = [dict(r) for r in conn.execute("SELECT * FROM knowledge_entries ORDER BY id ASC").fetchall()]
            corrections = [dict(r) for r in conn.execute("SELECT * FROM corrections ORDER BY id ASC").fetchall()]
            learn_events = [dict(r) for r in conn.execute("SELECT * FROM learning_events ORDER BY id ASC").fetchall()]

        if export_fmt == "json":
            payload = {
                "exported_at": _utc_now(),
                "format": "ultron_permanent_archive_v2",
                "retention_days": self.get_retention_policy(),
                "sessions": sessions,
                "messages": messages,
                "subconscious_memories": mems,
                "projects": projects,
                "knowledge_entries": knowledge,
                "corrections": corrections,
                "learning_events": learn_events,
            }
            target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            by_sess: dict[str, list[dict[str, Any]]] = {}
            for m in messages:
                by_sess.setdefault(str(m.get("session_id") or "default"), []).append(m)
            lines = [f"# ULTRON Permanent Conversation Archive", f"_Exported: {_utc_now()} | Sessions: {len(sessions)} | Messages: {len(messages)}_", ""]
            for s in sessions:
                sid = str(s["id"])
                lines.append(f"## {s.get('title') or sid} (`{sid}`)")
                if s.get("summary"):
                    lines.append(f"> {s['summary']}")
                lines.append("")
                for m in by_sess.get(sid, []):
                    rl = "YOU" if m.get("role") == "user" else "ULTRON"
                    lines.append(f"### {rl} ({m.get('created_at', '')})")
                    lines.append(str(m.get("content") or ""))
                    lines.append("")
            target.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        return {"ok": True, "path": str(target), "format": export_fmt, "sessions": len(sessions), "messages": len(messages)}

    def get_retention_policy(self) -> int:
        """Return user-configured retention days (0 = keep every conversation forever)."""
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM archive_settings WHERE key = 'retention_days'").fetchone()
        try:
            return max(0, int(row["value"])) if row else 0
        except (TypeError, ValueError):
            return 0

    def set_retention_policy(self, days: int) -> int:
        """Set explicit user-controlled retention days (0 = keep forever; never deletes automatically)."""
        safe = max(0, int(days or 0))
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO archive_settings (key, value, updated_at) VALUES ('retention_days', ?, ?)",
                (str(safe), _utc_now()),
            )
        return safe

    def apply_retention_policy(self) -> int:
        """Manually prune messages older than the user-configured retention window (no-op when retention_days == 0)."""
        days = self.get_retention_policy()
        if days <= 0:
            return 0
        with self._connect() as conn:
            victims = conn.execute(
                "SELECT id, content, coalesce(topics, '') AS topics, coalesce(session_id, 'default') AS session_id FROM messages WHERE created_at < datetime('now', ?)",
                (f"-{days} days",),
            ).fetchall()
            if not victims:
                return 0
            if getattr(self, "_has_fts5", False):
                for v in victims:
                    try:
                        conn.execute(
                            "INSERT INTO messages_fts(messages_fts, rowid, content, topics, session_id) VALUES ('delete', ?, ?, ?, ?)",
                            (int(v["id"]), v["content"], v["topics"], v["session_id"]),
                        )
                    except sqlite3.OperationalError:
                        pass
            cur = conn.execute(
                "DELETE FROM messages WHERE created_at < datetime('now', ?)",
                (f"-{days} days",),
            )
            return int(cur.rowcount or 0)

    # --- Persistent Knowledge Repository, Corrections & Learning Events ---
    def upsert_knowledge_entry(
        self,
        *,
        kind: str,
        title: str,
        content: str,
        category: str = "general",
        topic: str = "general",
        source_type: str = "manual",
        source_ref: str = "",
        source_url: str = "",
        retrieved_at: str = "",
        verified: bool = False,
        confidence: float = 0.85,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert or deduplicate a learned knowledge item by normalized SHA-256 content hash."""
        import hashlib

        clean_content = str(content or "").strip()
        if not clean_content:
            return {"ok": False, "error": "Knowledge content cannot be empty."}
        clean_title = str(title or clean_content[:72]).strip()[:160]
        norm = " ".join(clean_content.lower().split())
        digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        now = _utc_now()
        eff_ret = retrieved_at or now
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM knowledge_entries WHERE content_hash = ? LIMIT 1",
                (digest,),
            ).fetchone()
            if existing:
                row_d = dict(existing)
                conn.execute(
                    "UPDATE knowledge_entries SET updated_at = ?, confidence = MAX(confidence, ?), verified = MAX(verified, ?) WHERE id = ?",
                    (now, float(confidence), int(bool(verified)), int(row_d["id"])),
                )
                row_d["duplicate"] = True
                return row_d
            cur = conn.execute(
                """
                INSERT INTO knowledge_entries
                (kind, category, topic, title, content, content_hash, source_type, source_ref, source_url, retrieved_at, verified, confidence, metadata_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (kind or "learned").strip()[:40],
                    (category or "general").strip()[:60],
                    (topic or "general").strip()[:80],
                    clean_title,
                    clean_content[:MAX_STORED_MESSAGE_CHARS],
                    digest,
                    (source_type or "manual").strip()[:40],
                    str(source_ref or "")[:500],
                    str(source_url or "")[:500],
                    eff_ret,
                    int(bool(verified)),
                    float(confidence),
                    meta_json,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM knowledge_entries WHERE id = ?", (cur.lastrowid,)).fetchone()
            out = dict(row) if row else {}
            out["duplicate"] = False
            return out

    def update_knowledge_entry(self, entry_id: int, *, title: str | None = None, content: str | None = None, topic: str | None = None, verified: bool | None = None) -> dict[str, Any]:
        import hashlib

        eid = int(entry_id)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM knowledge_entries WHERE id = ?", (eid,)).fetchone()
            if not row:
                return {}
            new_title = row["title"] if title is None else str(title).strip()[:160]
            new_content = row["content"] if content is None else str(content).strip()[:MAX_STORED_MESSAGE_CHARS]
            new_topic = row["topic"] if topic is None else str(topic).strip()[:80]
            new_ver = int(row["verified"]) if verified is None else int(bool(verified))
            new_hash = hashlib.sha256(" ".join(new_content.lower().split()).encode("utf-8")).hexdigest()
            conn.execute(
                "UPDATE knowledge_entries SET title = ?, content = ?, content_hash = ?, topic = ?, verified = ?, updated_at = ? WHERE id = ?",
                (new_title, new_content, new_hash, new_topic, new_ver, _utc_now(), eid),
            )
            upd = conn.execute("SELECT * FROM knowledge_entries WHERE id = ?", (eid,)).fetchone()
            return dict(upd) if upd else {}

    def list_knowledge(self, *, kind: str = "", topic: str = "", days: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if kind.strip():
            clauses.append("lower(kind) = lower(?)")
            params.append(kind.strip())
        if topic.strip():
            esc = self._escape_like(topic.strip().lower())
            clauses.append("(lower(topic) LIKE ? ESCAPE '\\' OR lower(title) LIKE ? ESCAPE '\\' OR lower(content) LIKE ? ESCAPE '\\')")
            params.extend([f"%{esc}%", f"%{esc}%", f"%{esc}%"])
        if days is not None and int(days) > 0:
            clauses.append("created_at >= datetime('now', ?)")
            params.append(f"-{int(days)} days")
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(500, int(limit))))
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM knowledge_entries {where_sql} ORDER BY updated_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
            except ValueError:
                d["metadata"] = {}
            out.append(d)
        return out

    def search_knowledge(self, query: str, *, kind: str = "", limit: int = 8) -> list[dict[str, Any]]:
        items = self.list_knowledge(kind=kind, limit=250)
        if not (query or "").strip():
            return items[:limit]
        ranked = score_archive_candidates(query, items, limit=limit)
        return ranked

    def delete_knowledge_entry(self, entry_id: int) -> dict[str, Any] | None:
        eid = int(entry_id)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM knowledge_entries WHERE id = ?", (eid,)).fetchone()
            if not row:
                return None
            out = dict(row)
            conn.execute("DELETE FROM knowledge_entries WHERE id = ?", (eid,))
            return out

    def delete_knowledge_by_query(self, query: str) -> list[dict[str, Any]]:
        q = (query or "").strip().lower()
        if not q:
            return []
        esc = self._escape_like(q)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM knowledge_entries WHERE lower(topic) LIKE ? ESCAPE '\\' OR lower(title) LIKE ? ESCAPE '\\' OR lower(content) LIKE ? ESCAPE '\\' OR lower(source_ref) LIKE ? ESCAPE '\\'",
                (f"%{esc}%", f"%{esc}%", f"%{esc}%", f"%{esc}%"),
            ).fetchall()
            deleted = [dict(r) for r in rows]
            if deleted:
                ids = [int(d["id"]) for d in deleted]
                ph = ",".join("?" for _ in ids)
                conn.execute(f"DELETE FROM knowledge_entries WHERE id IN ({ph})", ids)
            return deleted

    def record_correction(
        self,
        *,
        session_id: str = "default",
        topic: str = "general",
        incorrect_claim: str = "",
        correction_text: str,
        context_prompt: str = "",
        verified_status: str = "unverified_user_claim",
        knowledge_id: int = 0,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO corrections
                (session_id, topic, incorrect_claim, correction_text, context_prompt, verified_status, knowledge_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (session_id or "default").strip()[:60],
                    (topic or "general").strip()[:80],
                    str(incorrect_claim or "")[:2000],
                    str(correction_text or "")[:4000],
                    str(context_prompt or "")[:1000],
                    str(verified_status or "unverified_user_claim")[:40],
                    int(knowledge_id or 0),
                    _utc_now(),
                ),
            )
            row = conn.execute("SELECT * FROM corrections WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def list_corrections(self, topic: str = "", limit: int = 30) -> list[dict[str, Any]]:
        safe_lim = max(1, min(200, int(limit)))
        with self._connect() as conn:
            if topic.strip():
                esc = self._escape_like(topic.strip().lower())
                rows = conn.execute(
                    "SELECT * FROM corrections WHERE lower(topic) LIKE ? ESCAPE '\\' OR lower(correction_text) LIKE ? ESCAPE '\\' OR lower(incorrect_claim) LIKE ? ESCAPE '\\' ORDER BY id DESC LIMIT ?",
                    (f"%{esc}%", f"%{esc}%", f"%{esc}%", safe_lim),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM corrections ORDER BY id DESC LIMIT ?", (safe_lim,)).fetchall()
        return [dict(r) for r in rows]

    def log_learning_event(
        self,
        event_type: str,
        summary: str,
        *,
        status: str = "ok",
        source_ref: str = "",
        error_message: str = "",
    ) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO learning_events (event_type, status, source_ref, summary, error_message, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    (event_type or "learn").strip()[:30],
                    (status or "ok").strip()[:30],
                    str(source_ref or "")[:500],
                    str(summary or "")[:600],
                    str(error_message or "")[:600],
                    _utc_now(),
                ),
            )
            row = conn.execute("SELECT * FROM learning_events WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def list_learning_events(self, *, status: str = "", event_type: str = "", limit: int = 50) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status.strip():
            clauses.append("lower(status) = lower(?)")
            params.append(status.strip())
        if event_type.strip():
            clauses.append("lower(event_type) = lower(?)")
            params.append(event_type.strip())
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(300, int(limit))))
        with self._connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM learning_events {where_sql} ORDER BY id DESC LIMIT ?",
                    params,
                ).fetchall()
            ]

    def backup_database(self, dest_path: str | Path | None = None) -> Path:
        """Create a consistent hot SQLite backup of the persistent memory database."""
        import shutil

        if dest_path is None:
            backup_dir = self.db_path.parent / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            target = backup_dir / f"{self.db_path.stem}_{stamp}.db"
        else:
            target = Path(dest_path)
            target.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as src:
            src.commit()
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
                dst.commit()
            finally:
                dst.close()
        return target

    def verify_integrity(self) -> tuple[bool, str]:
        """Run SQLite PRAGMA quick_check to verify database integrity."""
        try:
            with self._connect() as conn:
                row = conn.execute("PRAGMA quick_check").fetchone()
                status = str(row[0]) if row else "unknown"
                return (status.lower() == "ok", status)
        except Exception as exc:
            return (False, str(exc))

    def close(self) -> None:
        """Close any transient state held by the SQLite memory store."""
        return None
