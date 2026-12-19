"""Persistent SQLite memory store for ULTRON AI Butler (projects, tasks, notes, history)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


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
                """
            )
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(messages)").fetchall()]
            if "session_id" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN session_id TEXT DEFAULT 'default'")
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
            sub_cols = [r["name"] for r in conn.execute("PRAGMA table_info(subconscious_memories)").fetchall()]
            if "project_name" not in sub_cols:
                conn.execute("ALTER TABLE subconscious_memories ADD COLUMN project_name TEXT DEFAULT ''")
            if "source_session_id" not in sub_cols:
                conn.execute("ALTER TABLE subconscious_memories ADD COLUMN source_session_id TEXT DEFAULT ''")
            if "importance" not in sub_cols:
                conn.execute("ALTER TABLE subconscious_memories ADD COLUMN importance REAL DEFAULT 0.8")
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
        """Delete a non-default conversation session and its messages."""
        sid = (session_id or "").strip()
        if not sid or sid == "default":
            return False
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE coalesce(session_id, 'default') = ?", (sid,))
            cur = conn.execute("DELETE FROM sessions WHERE id = ?", (sid,))
            return bool(cur.rowcount)

    def log_message(self, role: str, content: str, session_id: str = "default") -> None:
        now = _utc_now()
        sid = session_id.strip() or "default"
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (sid, "General Butler" if sid == "default" else content[:40], now, now),
            )
            conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now, sid),
            )
            conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (sid, role, content[:8000], now),
            )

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
