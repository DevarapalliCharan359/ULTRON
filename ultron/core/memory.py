"""Persistent SQLite memory store for ULTRON AI Butler (projects, tasks, notes, history)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class ButlerMemory:
    """Thread-safe SQLite store for user projects, tasks, notes, and chat history."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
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
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    # --- Projects ---
    def register_project(
        self, name: str, path: str, description: str = "", stack: str = ""
    ) -> dict[str, Any]:
        resolved = str(Path(path).expanduser().resolve())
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
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE lower(name) = lower(?)", (name.strip(),)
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
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO tasks (title, project_name, priority, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
                (title.strip(), project_name.strip(), priority.strip(), _utc_now()),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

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
        ref = task_ref.strip().lstrip("#")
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

    # --- Notes / Long-term memory ---
    def add_note(
        self, content: str, key: str = "", project_name: str = ""
    ) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO notes (key, content, project_name, created_at) VALUES (?, ?, ?, ?)",
                (key.strip(), content.strip(), project_name.strip(), _utc_now()),
            )
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row) if row else {}

    def search_notes(self, query: str = "", limit: int = 15) -> list[dict[str, Any]]:
        q = query.strip()
        with self._connect() as conn:
            if not q:
                rows = conn.execute(
                    "SELECT * FROM notes ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM notes WHERE lower(content) LIKE lower(?) OR lower(key) LIKE lower(?) OR lower(project_name) LIKE lower(?) ORDER BY id DESC LIMIT ?",
                    (f"%{q}%", f"%{q}%", f"%{q}%", limit),
                ).fetchall()
            return [dict(r) for r in rows]

    # --- Conversation History ---
    def log_message(self, role: str, content: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (role, content, created_at) VALUES (?, ?, ?)",
                (role, content[:8000], _utc_now()),
            )

    def recent_messages(self, limit: int = 12) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, created_at FROM messages ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]
