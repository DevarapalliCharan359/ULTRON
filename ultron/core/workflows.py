"""Reusable Workflow Automation Engine for ULTRON.

Persists workflows in `ultron.db` (`workflows` table) with scheduling metadata, triggers,
conditional checks, pause/resume/cancel controls, execution logs, and mandatory approval gates
for consequential actions.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class WorkflowEngine:
    """SQLite-backed reusable workflow registry and safe executor."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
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
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    trigger_spec TEXT DEFAULT 'manual',
                    interval_sec INTEGER DEFAULT 0,
                    condition_json TEXT DEFAULT '{}',
                    params_json TEXT DEFAULT '{}',
                    requires_approval INTEGER DEFAULT 0,
                    state TEXT DEFAULT 'active',
                    run_count INTEGER DEFAULT 0,
                    last_run_at TEXT DEFAULT '',
                    last_result_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                """
            )

    def register_handler(self, kind: str, handler: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self._handlers[kind] = handler

    @staticmethod
    def _row_to_wf(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "workflow_id": str(r["workflow_id"]),
            "name": str(r["name"]),
            "kind": str(r["kind"]),
            "trigger_spec": str(r["trigger_spec"]),
            "interval_sec": int(r["interval_sec"]),
            "condition": json.loads(r["condition_json"] or "{}"),
            "params": json.loads(r["params_json"] or "{}"),
            "requires_approval": bool(r["requires_approval"]),
            "state": str(r["state"]),
            "run_count": int(r["run_count"]),
            "last_run_at": str(r["last_run_at"]),
            "last_result": json.loads(r["last_result_json"] or "{}"),
            "created_at": str(r["created_at"]),
        }

    def create_workflow(
        self,
        name: str,
        kind: str,
        *,
        trigger_spec: str = "manual",
        interval_sec: int = 0,
        condition: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        requires_approval: bool = False,
        workflow_id: str = "",
    ) -> dict[str, Any]:
        wid = workflow_id.strip() or f"wf_{uuid.uuid4().hex[:8]}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflows(workflow_id, name, kind, trigger_spec, interval_sec, condition_json, params_json, requires_approval, state, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (wid, name.strip()[:100], kind.strip()[:48], trigger_spec, max(0, int(interval_sec)),
                 json.dumps(condition or {}), json.dumps(params or {}), 1 if requires_approval else 0, now),
            )
        return self.get_workflow(wid) or {}

    def get_workflow(self, workflow_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM workflows WHERE workflow_id=?", (workflow_id,)).fetchone()
        return self._row_to_wf(row) if row else None

    def list_workflows(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM workflows ORDER BY created_at DESC").fetchall()
        return [self._row_to_wf(r) for r in rows]

    def set_state(self, workflow_id: str, state: str) -> dict[str, Any]:
        if state not in {"active", "paused", "cancelled"}:
            return {"ok": False, "error": f"Invalid workflow state '{state}'."}
        with self._connect() as conn:
            cur = conn.execute("UPDATE workflows SET state=? WHERE workflow_id=?", (state, workflow_id))
        return {"ok": cur.rowcount > 0, "workflow_id": workflow_id, "state": state}

    def run_workflow(
        self,
        workflow_id: str,
        *,
        approved: bool = False,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        wf = self.get_workflow(workflow_id)
        if not wf:
            return {"ok": False, "error": f"Workflow '{workflow_id}' not found."}
        if wf["state"] != "active":
            return {"ok": False, "error": f"Workflow '{workflow_id}' is {wf['state']}."}
        if wf["requires_approval"] and not approved:
            return {"ok": False, "requires_approval": True, "error": f"Workflow '{wf['name']}' requires explicit approval before running."}

        cond = wf["condition"] or {}
        if cond and context:
            for k, expected in cond.items():
                if context.get(k) != expected:
                    return {"ok": True, "skipped": True, "reason": f"Condition '{k}=={expected}' not met."}

        handler = self._handlers.get(wf["kind"])
        if handler is None:
            return {"ok": False, "error": f"No handler registered for workflow kind '{wf['kind']}'."}
        try:
            result = dict(handler(wf["params"]) or {})
            ok = bool(result.get("ok", True))
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
            ok = False

        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE workflows SET run_count=run_count+1, last_run_at=?, last_result_json=? WHERE workflow_id=?",
                (now, json.dumps(result, ensure_ascii=False, default=str), workflow_id),
            )
        return {"ok": ok, "workflow_id": workflow_id, "result": result, "ran_at": now}
