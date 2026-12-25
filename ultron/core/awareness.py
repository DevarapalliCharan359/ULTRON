"""Environment awareness, configurable proactive monitoring, and honest external integration adapters."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ultron.skills import app_verifier, win11_settings


class EnvironmentAwareness:
    """Read-only snapshot of local CPU, RAM, storage, running windows, tasks, and active errors."""

    def __init__(self, memory: Any = None, subconscious: Any = None) -> None:
        self.memory = memory
        self.subconscious = subconscious

    def snapshot(self) -> dict[str, Any]:
        health = {}
        try:
            health = dict(app_verifier.system_health_snapshot() or {})
        except Exception:
            health = {}

        windows: list[str] = []
        try:
            wres = win11_settings.list_open_windows(limit=12)
            if isinstance(wres, dict) and wres.get("ok"):
                windows = [str(w) for w in (wres.get("windows") or [])[:12]]
        except Exception:
            pass

        pending_tasks: list[dict[str, Any]] = []
        active_goals: list[dict[str, Any]] = []
        recurring_errors: list[dict[str, Any]] = []
        if self.memory is not None:
            try:
                pending_tasks = list(self.memory.list_tasks(status="pending") or [])[:10]
            except Exception:
                pass
            try:
                active_goals = [
                    g for g in (self.memory.list_goal_runs(limit=10) or [])
                    if str(g.get("status", "")).lower() in {"running", "pending"}
                ]
            except Exception:
                pass
            try:
                recurring_errors = list(self.memory.recurring_error_episodes(min_count=2, limit=5) or [])
            except Exception:
                pass

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "health": health,
            "open_windows": windows,
            "pending_tasks": pending_tasks,
            "active_goals": active_goals,
            "recurring_errors": recurring_errors,
        }


class ProactiveMonitor:
    """Configurable, non-intrusive proactive suggestion generator."""

    def __init__(
        self,
        awareness: EnvironmentAwareness,
        *,
        enabled: bool = False,
        cpu_warn_pct: float = 90.0,
        ram_warn_pct: float = 88.0,
        disk_min_gb: float = 10.0,
    ) -> None:
        self.awareness = awareness
        self.enabled = bool(enabled)
        self.cpu_warn_pct = float(cpu_warn_pct)
        self.ram_warn_pct = float(ram_warn_pct)
        self.disk_min_gb = float(disk_min_gb)

    def evaluate(self, *, force: bool = False) -> list[dict[str, str]]:
        """Return concise actionable advisories without spamming or acting unprompted."""
        if not (self.enabled or force):
            return []
        snap = self.awareness.snapshot()
        health = snap.get("health") or {}
        alerts: list[dict[str, str]] = []

        cpu = float(health.get("cpu_percent") or 0.0)
        ram = float(health.get("ram_percent") or 0.0)
        free_gb = float(health.get("c_free_gb") or 999.0)
        drive = str(health.get("drive") or "C:")

        if cpu >= self.cpu_warn_pct:
            alerts.append({"kind": "system", "severity": "warning", "message": f"CPU usage is high ({cpu:.0f}%). Check heavy background apps."})
        if ram >= self.ram_warn_pct:
            alerts.append({"kind": "system", "severity": "warning", "message": f"RAM usage is elevated ({ram:.0f}% of 16 GB). Closing unused tabs/processes may help."})
        if free_gb < self.disk_min_gb:
            alerts.append({"kind": "storage", "severity": "warning", "message": f"Low free storage on {drive} ({free_gb:.1f} GB remaining)."})
        if snap.get("recurring_errors"):
            top = snap["recurring_errors"][0]
            alerts.append({"kind": "error", "severity": "info", "message": f"Recurring issue detected: {str(top.get('error_text') or '')[:120]}."})
        if snap.get("pending_tasks"):
            alerts.append({"kind": "tasks", "severity": "info", "message": f"{len(snap['pending_tasks'])} pending task(s) tracked; top item: {str(snap['pending_tasks'][0].get('title') or '')[:80]}."})
        return alerts


class CalendarAdapter:
    """Honest calendar integration boundary (reports unavailable until OAuth credentials are configured)."""

    def __init__(self, credentials_configured: bool = False) -> None:
        self.credentials_configured = bool(credentials_configured)

    def status(self) -> dict[str, Any]:
        if not self.credentials_configured:
            return {
                "connected": False,
                "status": "unavailable",
                "message": "Calendar integration is not connected. Configure Google Calendar or Microsoft Graph OAuth credentials to enable live calendar access.",
            }
        return {"connected": True, "status": "ready", "message": "Calendar provider connected."}

    def list_upcoming_events(self, limit: int = 10) -> dict[str, Any]:
        st = self.status()
        if not st["connected"]:
            return {"ok": False, **st, "events": []}
        return {"ok": False, "status": "planned", "message": "Live calendar sync adapter pending OAuth token flow.", "events": []}
