"""Persistent, Restart-Safe Task Management Engine for ULTRON.

Stores full task state in the existing `ultron.db` (`persistent_tasks` table):
- original objective, dependency-ordered plan, completed/pending steps, current step
- errors, tool results, required approvals, idempotency keys (prevents duplicate execution)
- pause, resume, cancel, progress report, and approval revalidation across restarts
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from ultron.core.planning import PlanStep, TaskPlan


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class PersistentTaskManager:
    """SQLite-backed task state machine supporting restart recovery, idempotency, and approval gates."""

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
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS persistent_tasks (
                    task_id TEXT PRIMARY KEY,
                    objective TEXT NOT NULL,
                    task_type TEXT DEFAULT 'goal',
                    state TEXT DEFAULT 'pending',
                    plan_json TEXT DEFAULT '{}',
                    completed_steps_json TEXT DEFAULT '[]',
                    pending_steps_json TEXT DEFAULT '[]',
                    current_step_id TEXT DEFAULT '',
                    errors_json TEXT DEFAULT '[]',
                    tool_results_json TEXT DEFAULT '{}',
                    required_approvals_json TEXT DEFAULT '[]',
                    granted_approvals_json TEXT DEFAULT '[]',
                    executed_keys_json TEXT DEFAULT '[]',
                    next_action TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ptasks_state ON persistent_tasks(state);
                """
            )

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> dict[str, Any]:
        def _j(raw: Any, default: Any) -> Any:
            try:
                return json.loads(raw) if raw else default
            except Exception:
                return default

        return {
            "task_id": str(row["task_id"]),
            "objective": str(row["objective"]),
            "task_type": str(row["task_type"]),
            "state": str(row["state"]),
            "plan": _j(row["plan_json"], {}),
            "completed_steps": _j(row["completed_steps_json"], []),
            "pending_steps": _j(row["pending_steps_json"], []),
            "current_step_id": str(row["current_step_id"]),
            "errors": _j(row["errors_json"], []),
            "tool_results": _j(row["tool_results_json"], {}),
            "required_approvals": _j(row["required_approvals_json"], []),
            "granted_approvals": _j(row["granted_approvals_json"], []),
            "executed_keys": _j(row["executed_keys_json"], []),
            "next_action": str(row["next_action"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def create_task(
        self,
        objective: str,
        plan: TaskPlan,
        *,
        task_type: str = "goal",
        task_id: str = "",
    ) -> dict[str, Any]:
        tid = task_id.strip() or str(uuid.uuid4())[:10]
        now = _utc_now()
        order = plan.execution_order()
        pending = list(order)
        first = pending[0] if pending else ""
        approvals = list(plan.requires_approval_steps)
        state = "awaiting_approval" if (first and first in approvals) else "pending"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO persistent_tasks(
                    task_id, objective, task_type, state, plan_json, completed_steps_json,
                    pending_steps_json, current_step_id, required_approvals_json,
                    next_action, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    objective.strip(),
                    task_type,
                    state,
                    json.dumps(plan.to_dict(), ensure_ascii=False),
                    json.dumps(pending),
                    first,
                    json.dumps(approvals),
                    f"Execute step '{first}'" if first else "Complete",
                    now,
                    now,
                ),
            )
        return self.get_task(tid) or {}

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM persistent_tasks WHERE task_id=?", (task_id,)).fetchone()
        return self._row_to_task(row) if row else None

    def list_tasks(self, *, state: str = "", limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if state:
                rows = conn.execute(
                    "SELECT * FROM persistent_tasks WHERE state=? ORDER BY updated_at DESC LIMIT ?",
                    (state, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM persistent_tasks ORDER BY updated_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def pause_task(self, task_id: str, reason: str = "") -> dict[str, Any]:
        task = self.get_task(task_id)
        if not task:
            return {"ok": False, "error": f"Task '{task_id}' not found."}
        if task["state"] in {"completed", "cancelled"}:
            return {"ok": False, "error": f"Cannot pause task in state '{task['state']}'."}
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE persistent_tasks SET state='paused', next_action=?, updated_at=? WHERE task_id=?",
                (reason or f"Paused at step '{task['current_step_id']}'.", now, task_id),
            )
        return {"ok": True, "task": self.get_task(task_id)}

    def grant_approval(self, task_id: str, step_id: str) -> dict[str, Any]:
        task = self.get_task(task_id)
        if not task:
            return {"ok": False, "error": f"Task '{task_id}' not found."}
        granted = list(task["granted_approvals"])
        if step_id not in granted:
            granted.append(step_id)
        new_state = task["state"]
        if new_state == "awaiting_approval" and task["current_step_id"] == step_id:
            new_state = "pending"
        with self._connect() as conn:
            conn.execute(
                "UPDATE persistent_tasks SET granted_approvals_json=?, state=?, updated_at=? WHERE task_id=?",
                (json.dumps(granted), new_state, _utc_now(), task_id),
            )
        return {"ok": True, "task": self.get_task(task_id)}

    def resume_task(self, task_id: str) -> dict[str, Any]:
        """Resume a paused/pending task, revalidating required approvals before consequential steps."""
        task = self.get_task(task_id)
        if not task:
            return {"ok": False, "error": f"Task '{task_id}' not found."}
        if task["state"] in {"completed", "cancelled"}:
            return {"ok": False, "error": f"Task '{task_id}' is already {task['state']}."}
        cur = task["current_step_id"]
        if cur and cur in task["required_approvals"] and cur not in task["granted_approvals"]:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE persistent_tasks SET state='awaiting_approval', next_action=?, updated_at=? WHERE task_id=?",
                    (f"Explicit approval required before resuming step '{cur}'.", _utc_now(), task_id),
                )
            return {
                "ok": False,
                "requires_approval": True,
                "step_id": cur,
                "task": self.get_task(task_id),
                "error": f"Step '{cur}' requires revalidated user approval before resuming.",
            }
        with self._connect() as conn:
            conn.execute(
                "UPDATE persistent_tasks SET state='running', next_action=?, updated_at=? WHERE task_id=?",
                (f"Resume step '{cur}'" if cur else "Complete", _utc_now(), task_id),
            )
        return {"ok": True, "task": self.get_task(task_id)}

    def cancel_task(self, task_id: str, reason: str = "Cancelled by user.") -> dict[str, Any]:
        task = self.get_task(task_id)
        if not task:
            return {"ok": False, "error": f"Task '{task_id}' not found."}
        with self._connect() as conn:
            conn.execute(
                "UPDATE persistent_tasks SET state='cancelled', next_action=?, updated_at=? WHERE task_id=?",
                (reason, _utc_now(), task_id),
            )
        return {"ok": True, "task": self.get_task(task_id)}

    def record_step_result(
        self,
        task_id: str,
        step_id: str,
        *,
        ok: bool,
        result: Any = None,
        error: str = "",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        """Persist step outcome, preventing duplicate execution via idempotency keys."""
        task = self.get_task(task_id)
        if not task:
            return {"ok": False, "error": f"Task '{task_id}' not found."}
        if task["state"] == "cancelled":
            return {"ok": False, "error": "Task is cancelled."}

        idem = idempotency_key or f"{task_id}:{step_id}"
        exec_keys = list(task["executed_keys"])
        if ok and idem in exec_keys:
            return {"ok": True, "duplicate_skipped": True, "task": task}

        # Revalidate approval gate for consequential steps
        if step_id in task["required_approvals"] and step_id not in task["granted_approvals"]:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE persistent_tasks SET state='awaiting_approval', current_step_id=?, next_action=?, updated_at=? WHERE task_id=?",
                    (step_id, f"Approval required before executing step '{step_id}'.", _utc_now(), task_id),
                )
            return {
                "ok": False,
                "requires_approval": True,
                "error": f"Step '{step_id}' requires explicit approval before execution.",
                "task": self.get_task(task_id),
            }

        completed = list(task["completed_steps"])
        pending = list(task["pending_steps"])
        errors = list(task["errors"])
        tool_results = dict(task["tool_results"])
        plan = dict(task["plan"])

        if ok:
            if step_id not in completed:
                completed.append(step_id)
            if step_id in pending:
                pending.remove(step_id)
            if idem not in exec_keys:
                exec_keys.append(idem)
            tool_results[step_id] = result
            for s in plan.get("steps", []):
                if s.get("step_id") == step_id:
                    s["status"] = "completed"
                    s["result_summary"] = str(result)[:300]
            next_step = pending[0] if pending else ""
            if not next_step:
                new_state = "completed"
                next_action = "All steps completed and recorded."
            elif next_step in task["required_approvals"] and next_step not in task["granted_approvals"]:
                new_state = "awaiting_approval"
                next_action = f"Approval required before executing step '{next_step}'."
            else:
                new_state = "running"
                next_action = f"Execute step '{next_step}'."
        else:
            errors.append({"step_id": step_id, "error": str(error)[:400], "timestamp": _utc_now()})
            for s in plan.get("steps", []):
                if s.get("step_id") == step_id:
                    s["status"] = "failed"
                    s["result_summary"] = str(error)[:300]
            next_step = step_id
            new_state = "failed"
            next_action = f"Review failure at step '{step_id}' before retrying."

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE persistent_tasks SET
                    state=?, plan_json=?, completed_steps_json=?, pending_steps_json=?,
                    current_step_id=?, errors_json=?, tool_results_json=?,
                    executed_keys_json=?, next_action=?, updated_at=?
                WHERE task_id=?
                """,
                (
                    new_state,
                    json.dumps(plan, ensure_ascii=False),
                    json.dumps(completed),
                    json.dumps(pending),
                    next_step,
                    json.dumps(errors, ensure_ascii=False),
                    json.dumps(tool_results, ensure_ascii=False, default=str),
                    json.dumps(exec_keys),
                    next_action,
                    _utc_now(),
                    task_id,
                ),
            )
        return {"ok": ok, "duplicate_skipped": False, "task": self.get_task(task_id)}

    def progress_report(self, task_id: str) -> dict[str, Any]:
        task = self.get_task(task_id)
        if not task:
            return {"ok": False, "error": f"Task '{task_id}' not found."}
        total = len(task["plan"].get("steps", [])) or (len(task["completed_steps"]) + len(task["pending_steps"]))
        done = len(task["completed_steps"])
        pct = round((done / total) * 100, 1) if total > 0 else 0.0
        return {
            "ok": True,
            "task_id": task_id,
            "objective": task["objective"],
            "state": task["state"],
            "progress_pct": pct,
            "completed_count": done,
            "total_steps": total,
            "current_step_id": task["current_step_id"],
            "next_action": task["next_action"],
            "errors_count": len(task["errors"]),
        }
