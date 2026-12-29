"""Environment awareness, configurable proactive monitoring, and credential-safe Calendar adapters."""

from __future__ import annotations

import os
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from ultron.skills import app_verifier, win11_settings


def _parse_ics_datetime(raw: str) -> datetime | None:
    """Parse common RFC 5545 DTSTART/DTEND values (UTC Z, local naive ISO, or YYYYMMDD date)."""
    s = (raw or "").strip()
    if not s:
        return None
    for fmt, is_utc in (
        ("%Y%m%dT%H%M%SZ", True),
        ("%Y%m%dT%H%M%S", False),
        ("%Y%m%d", False),
    ):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=timezone.utc) if is_utc else dt.astimezone(timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _unescape_ics_text(text: str) -> str:
    return (
        str(text or "")
        .replace("\\n", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def parse_ics_events(
    ics_text: str,
    *,
    now: datetime | None = None,
    days_ahead: int = 7,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Parse upcoming VEVENT blocks from an RFC 5545 .ics calendar payload."""
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = ref_now + timedelta(days=max(1, int(days_ahead)))
    # Normalize line endings (including doubled CR from Windows text-mode writes) and unfold RFC 5545 continuations
    norm = str(ics_text or "").replace("\r\r\n", "\n").replace("\r\n", "\n").replace("\r", "\n")
    unfolded = re.sub(r"\n[ \t]", "", norm)
    events: list[dict[str, Any]] = []
    in_event = False
    cur: dict[str, str] = {}
    for line in unfolded.splitlines():
        s = line.strip()
        up = s.upper()
        if up == "BEGIN:VEVENT":
            in_event = True
            cur = {}
            continue
        if up == "END:VEVENT" and in_event:
            in_event = False
            start_dt = _parse_ics_datetime(cur.get("DTSTART", ""))
            if start_dt is None:
                continue
            if start_dt < (ref_now - timedelta(hours=2)) or start_dt > cutoff:
                continue
            end_dt = _parse_ics_datetime(cur.get("DTEND", ""))
            events.append(
                {
                    "summary": _unescape_ics_text(cur.get("SUMMARY", "Untitled event"))[:160],
                    "start": start_dt.isoformat(),
                    "end": end_dt.isoformat() if end_dt else "",
                    "location": _unescape_ics_text(cur.get("LOCATION", ""))[:120],
                    "description": _unescape_ics_text(cur.get("DESCRIPTION", ""))[:240],
                    "source": "ics",
                }
            )
            continue
        if in_event and ":" in s:
            key_part, val = s.split(":", 1)
            base_key = key_part.split(";", 1)[0].strip().upper()
            cur[base_key] = val.strip()
    events.sort(key=lambda e: e["start"])
    return events[: max(1, min(50, int(limit)))]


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
                recurring_errors = list(self.memory.recurring_error_episodes(min_hits=2, limit=5) or [])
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
        calendar: CalendarAdapter | None = None,
    ) -> None:
        self.awareness = awareness
        self.enabled = bool(enabled)
        self.cpu_warn_pct = float(cpu_warn_pct)
        self.ram_warn_pct = float(ram_warn_pct)
        self.disk_min_gb = float(disk_min_gb)
        self.calendar = calendar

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
        if self.calendar is not None and self.calendar.status().get("connected"):
            cal_res = self.calendar.list_upcoming_events(limit=3, days_ahead=1)
            if cal_res.get("ok") and cal_res.get("events"):
                ev = cal_res["events"][0]
                alerts.append({"kind": "calendar", "severity": "info", "message": f"Upcoming event: {ev.get('summary', 'Event')} at {ev.get('start', '')}."})
        return alerts


class CalendarAdapter:
    """Credential-safe calendar adapter supporting local .ics files and optional Google Calendar OAuth."""

    def __init__(
        self,
        credentials_configured: bool = False,
        *,
        config: Any = None,
        provider: str = "",
        ics_path: str = "",
        google_token_env: str = "GOOGLE_CALENDAR_TOKEN",
        google_calendar_id: str = "primary",
    ) -> None:
        self.config = config
        self._legacy_configured = bool(credentials_configured)
        self._provider_override = (provider or "").strip().lower()
        self._ics_override = str(ics_path or "").strip()
        self._token_env_override = (google_token_env or "GOOGLE_CALENDAR_TOKEN").strip()
        self._cal_id_override = (google_calendar_id or "primary").strip()

    def _effective_settings(self) -> tuple[bool, str, str, str, str]:
        cfg = self.config
        if cfg is not None:
            enabled = bool(getattr(cfg, "enabled", False))
            prov = (self._provider_override or str(getattr(cfg, "provider", "none") or "none")).strip().lower()
            ics_p = self._ics_override or str(getattr(cfg, "ics_path", "") or "").strip()
            tok_env = str(getattr(cfg, "google_token_env", self._token_env_override) or self._token_env_override).strip()
            cal_id = str(getattr(cfg, "google_calendar_id", self._cal_id_override) or self._cal_id_override).strip()
            return enabled, prov, ics_p, tok_env, cal_id
        if self._provider_override:
            return True, self._provider_override, self._ics_override, self._token_env_override, self._cal_id_override
        if self._ics_override:
            return True, "ics", self._ics_override, self._token_env_override, self._cal_id_override
        return self._legacy_configured, ("google_calendar" if self._legacy_configured else "none"), "", self._token_env_override, self._cal_id_override

    def status(self) -> dict[str, Any]:
        enabled, prov, ics_p, tok_env, _cal_id = self._effective_settings()
        if not enabled or prov in {"", "none"}:
            return {
                "connected": False,
                "provider": "none",
                "status": "unavailable",
                "message": "Calendar integration is not connected. Configure a local .ics file (`calendar.provider='ics'`) or Google Calendar env token (`GOOGLE_CALENDAR_TOKEN`).",
            }
        if prov == "ics":
            p = Path(ics_p).expanduser() if ics_p else None
            if p is not None and p.is_file():
                return {"connected": True, "provider": "ics", "status": "ready", "ics_path": str(p), "message": f"Local ICS calendar ready ({p.name})."}
            return {"connected": False, "provider": "ics", "status": "missing_file", "message": f"ICS calendar file not found: {ics_p or '(unset)'}."}
        if prov == "google_calendar":
            tok_present = bool((os.environ.get(tok_env) or "").strip())
            if tok_present:
                return {"connected": True, "provider": "google_calendar", "status": "ready", "message": f"Google Calendar ready (token loaded from env var `{tok_env}`; value hidden)."}
            return {"connected": False, "provider": "google_calendar", "status": "auth_missing", "message": f"Set OAuth bearer token in environment variable `{tok_env}` (never stored in config.json)."}
        return {"connected": False, "provider": prov, "status": "unsupported_provider", "message": f"Unsupported calendar provider `{prov}`."}

    def list_upcoming_events(
        self,
        limit: int = 10,
        *,
        days_ahead: int = 7,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        st = self.status()
        if not st["connected"]:
            return {"ok": False, **st, "events": []}
        _enabled, prov, ics_p, tok_env, cal_id = self._effective_settings()
        if prov == "ics":
            try:
                raw = Path(ics_p).expanduser().read_bytes().decode("utf-8", errors="replace")
                events = parse_ics_events(raw, now=now, days_ahead=days_ahead, limit=limit)
                return {"ok": True, "provider": "ics", "status": "ready", "events": events, "credentials_exposed": False}
            except OSError as exc:
                return {"ok": False, "provider": "ics", "status": "error", "message": f"Failed reading ICS calendar: {exc}", "events": []}
        if prov == "google_calendar":
            token = (os.environ.get(tok_env) or "").strip()
            if not token:
                return {"ok": False, "provider": "google_calendar", "status": "auth_missing", "message": f"Missing env token `{tok_env}`.", "events": []}
            ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
            time_max = ref_now + timedelta(days=max(1, int(days_ahead)))
            safe_cal_id = urllib.parse.quote(cal_id, safe="")
            url = f"https://www.googleapis.com/calendar/v3/calendars/{safe_cal_id}/events"
            try:
                resp = requests.get(
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                    params={
                        "singleEvents": "true",
                        "orderBy": "startTime",
                        "timeMin": ref_now.isoformat().replace("+00:00", "Z"),
                        "timeMax": time_max.isoformat().replace("+00:00", "Z"),
                        "maxResults": max(1, min(50, int(limit))),
                    },
                    timeout=10,
                )
                if not resp.ok:
                    return {"ok": False, "provider": "google_calendar", "status": f"http_{resp.status_code}", "message": f"Google Calendar API returned HTTP {resp.status_code}.", "events": [], "credentials_exposed": False}
                items = (resp.json() or {}).get("items") or []
                events = [
                    {
                        "summary": str(it.get("summary") or "Untitled event")[:160],
                        "start": str((it.get("start") or {}).get("dateTime") or (it.get("start") or {}).get("date") or ""),
                        "end": str((it.get("end") or {}).get("dateTime") or (it.get("end") or {}).get("date") or ""),
                        "location": str(it.get("location") or "")[:120],
                        "description": str(it.get("description") or "")[:240],
                        "source": "google_calendar",
                    }
                    for it in items
                    if isinstance(it, dict)
                ]
                return {"ok": True, "provider": "google_calendar", "status": "ready", "events": events, "credentials_exposed": False}
            except Exception as exc:
                # Never risk echoing Bearer header/token in exception strings
                return {"ok": False, "provider": "google_calendar", "status": "error", "message": f"Google Calendar request failed ({type(exc).__name__}).", "events": [], "credentials_exposed": False}
        return {"ok": False, **st, "events": []}


def read_git_workspace_health(repo_root: str | Path) -> dict[str, Any]:
    """Strictly read-only Git workspace status check (zero fetch, zero mutations)."""
    import subprocess

    root = Path(repo_root).expanduser()
    if not root.is_dir():
        return {"ok": False, "error": f"Path not found: {root}"}
    try:
        br = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if br.returncode != 0:
            return {"ok": False, "error": "Not a Git repository."}
        sha = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        st = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain=v1"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        dirty = [ln for ln in (st.stdout or "").splitlines() if ln.strip()]
        return {
            "ok": True,
            "path": str(root),
            "branch": (br.stdout or "").strip(),
            "head": (sha.stdout or "").strip(),
            "dirty_count": len(dirty),
            "clean": len(dirty) == 0,
            "dirty_preview": dirty[:8],
        }
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def build_unified_briefing(
    *,
    calendar: CalendarAdapter | None = None,
    task_manager: Any = None,
    memory: Any = None,
    workspace_roots: list[str | Path] | None = None,
    voice_mode: bool = False,
) -> dict[str, Any]:
    """Build a text-first proactive morning briefing combining calendar, tasks, errors, and read-only Git health."""
    sections: list[str] = []
    cal_events: list[dict[str, Any]] = []
    if calendar is not None and calendar.status().get("connected"):
        cres = calendar.list_upcoming_events(limit=5, days_ahead=1)
        if cres.get("ok"):
            cal_events = list(cres.get("events") or [])
    if cal_events:
        lines = [f"- {e.get('summary', 'Event')} ({str(e.get('start', ''))[:16]})" for e in cal_events[:5]]
        sections.append("**Upcoming Calendar (24h)**\n" + "\n".join(lines))
    else:
        sections.append("**Upcoming Calendar (24h)**\n- No connected upcoming events.")

    pending_tasks: list[dict[str, Any]] = []
    if task_manager is not None and hasattr(task_manager, "list_tasks"):
        try:
            pending_tasks = list(task_manager.list_tasks(state="pending", limit=10) or [])
        except Exception:
            pending_tasks = []
    if memory is not None and hasattr(memory, "list_tasks") and not pending_tasks:
        try:
            pending_tasks = list(memory.list_tasks(status="pending") or [])[:10]
        except Exception:
            pending_tasks = []
    if pending_tasks:
        tlines = [f"- {str(t.get('goal') or t.get('title') or 'Task')[:100]}" for t in pending_tasks[:5]]
        sections.append(f"**Pending Tasks ({len(pending_tasks)})**\n" + "\n".join(tlines))
    else:
        sections.append("**Pending Tasks**\n- Clear.")

    recurring: list[dict[str, Any]] = []
    if memory is not None and hasattr(memory, "recurring_error_episodes"):
        try:
            recurring = list(memory.recurring_error_episodes(min_hits=2, limit=5) or [])
        except Exception:
            recurring = []
    if recurring:
        elines = [f"- {str(e.get('signature') or e.get('error_text') or '')[:110]} ({int(e.get('hits') or 2)}x)" for e in recurring[:3]]
        sections.append("**Recurring Errors**\n" + "\n".join(elines))

    git_items: list[dict[str, Any]] = []
    for root in (workspace_roots or []):
        info = read_git_workspace_health(root)
        if info.get("ok"):
            git_items.append(info)
    if git_items:
        glines = []
        for g in git_items:
            status_lbl = "clean" if g["clean"] else f"{g['dirty_count']} uncommitted"
            glines.append(f"- `{g['branch']}` @ `{g['head']}` ({status_lbl})")
        sections.append("**Git Workspace Health (read-only)**\n" + "\n".join(glines))

    text = "\n\n".join(sections)
    spoken = ""
    if voice_mode:
        dirty_ws = sum(1 for g in git_items if not g.get("clean"))
        spoken = (
            f"You have {len(cal_events)} calendar event{'s' if len(cal_events) != 1 else ''}, "
            f"{len(pending_tasks)} pending task{'s' if len(pending_tasks) != 1 else ''}, "
            f"and {len(recurring)} recurring issue{'s' if len(recurring) != 1 else ''}"
            + (f", with {dirty_ws} workspace{'s' if dirty_ws != 1 else ''} carrying uncommitted changes." if dirty_ws else ".")
        )

    return {
        "ok": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "text": text,
        "spoken_summary": spoken,
        "calendar_events": cal_events,
        "pending_tasks": pending_tasks,
        "recurring_errors": recurring,
        "git_health": git_items,
    }
