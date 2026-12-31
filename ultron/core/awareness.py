"""Environment awareness, configurable proactive monitoring, and credential-safe Calendar adapters."""

from __future__ import annotations

import os
import re
import time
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


def is_quiet_hours(
    now: datetime | None = None,
    *,
    start_hour: int = 22,
    end_hour: int = 7,
) -> bool:
    """Return True when local hour falls inside the configured quiet window (supports overnight wrap)."""
    ref = now or datetime.now()
    h = int(ref.hour)
    s = int(start_hour) % 24
    e = int(end_hour) % 24
    if s == e:
        return False
    if s < e:
        return s <= h < e
    return h >= s or h < e


def is_fullscreen_app_active() -> bool:
    """Best-effort Win32 check suppressing proactive alerts while a fullscreen game/video/presentation runs."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd or hwnd == user32.GetDesktopWindow() or hwnd == user32.GetShellWindow():
            return False
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        return rect.left <= 0 and rect.top <= 0 and rect.right >= sw and rect.bottom >= sh
    except Exception:
        return False


class BackgroundWatchCoordinator:
    """Quiet-hours, fullscreen-aware, deduped coordinator for diff-based watches.

    Unifies ProactiveMonitor, read-only security watchdog diffs, Git workspace health transitions,
    and WebsiteMonitor checks without spamming notifications or running heavy polling loops.
    """

    def __init__(
        self,
        *,
        proactive: ProactiveMonitor | None = None,
        website_monitor: Any = None,
        workspace_roots: list[str | Path] | None = None,
        quiet_start_hour: int = 22,
        quiet_end_hour: int = 7,
        cooldown_sec: float = 1800.0,
        suppress_fullscreen: bool = True,
    ) -> None:
        self.proactive = proactive
        self.website_monitor = website_monitor
        self.workspace_roots = [Path(r) for r in (workspace_roots or [])]
        self.quiet_start_hour = int(quiet_start_hour)
        self.quiet_end_hour = int(quiet_end_hour)
        self.cooldown_sec = max(60.0, float(cooldown_sec))
        self.suppress_fullscreen = bool(suppress_fullscreen)
        self._last_sent: dict[str, float] = {}
        self._sec_baseline: dict[str, Any] | None = None
        self._git_baseline: dict[str, tuple[bool, int]] = {}
        self._history: list[dict[str, Any]] = []

    def _can_emit(self, key: str, now_ts: float) -> bool:
        last = self._last_sent.get(key)
        if last is not None and (now_ts - last) < self.cooldown_sec:
            return False
        self._last_sent[key] = now_ts
        return True

    def status(self) -> dict[str, Any]:
        return {
            "quiet_hours_active": is_quiet_hours(start_hour=self.quiet_start_hour, end_hour=self.quiet_end_hour),
            "quiet_window": f"{self.quiet_start_hour:02d}:00-{self.quiet_end_hour:02d}:00",
            "suppress_fullscreen": self.suppress_fullscreen,
            "fullscreen_active": is_fullscreen_app_active() if self.suppress_fullscreen else False,
            "cooldown_sec": self.cooldown_sec,
            "security_baseline_captured": self._sec_baseline is not None,
            "workspace_roots": [str(r) for r in self.workspace_roots],
            "recent_alerts": len(self._history),
        }

    def tick(
        self,
        *,
        force: bool = False,
        check_security: bool = True,
        check_git: bool = True,
        check_websites: bool = False,
        now_dt: datetime | None = None,
        security_fn: Any = None,
        git_fn: Any = None,
    ) -> dict[str, Any]:
        """Run one lightweight watch cycle and return only newly triggered, non-suppressed alerts."""
        quiet = is_quiet_hours(now=now_dt, start_hour=self.quiet_start_hour, end_hour=self.quiet_end_hour)
        fullscreen = is_fullscreen_app_active() if self.suppress_fullscreen else False
        if not force and (quiet or fullscreen):
            return {
                "ok": True,
                "suppressed": True,
                "reason": "quiet_hours" if quiet else "fullscreen_active",
                "alerts": [],
            }

        now_ts = (now_dt.timestamp() if now_dt is not None else time.time())
        alerts: list[dict[str, str]] = []

        # 1. Proactive CPU/RAM/disk + upcoming calendar alerts
        if self.proactive is not None:
            try:
                for al in self.proactive.evaluate(force=force):
                    key = f"proactive:{al.get('kind', '')}:{al.get('message', '')[:48]}"
                    if self._can_emit(key, now_ts):
                        alerts.append(dict(al))
            except Exception:
                pass

        # 2. Diff-based read-only security watchdog (first tick sets baseline silently!)
        if check_security:
            try:
                if security_fn is None:
                    from ultron.core.diagnostics import run_security_watchdog

                    security_fn = run_security_watchdog
                snap = security_fn()
                cur_ports = {f"{p.get('ip')}:{p.get('port')}" for p in (snap.get("exposed_ports") or [])}
                cur_runs = {str(s.get("name") or "") for s in (snap.get("startup_entries") or [])}
                cur_uns = {str(u.get("file") or "") for u in (snap.get("unsigned_downloads") or [])}
                cur_clip = bool(snap.get("clipboard_secret_warning", False))
                if self._sec_baseline is None:
                    self._sec_baseline = {
                        "ports": cur_ports,
                        "runs": cur_runs,
                        "unsigned": cur_uns,
                        "clipboard_secret": False,
                    }
                    # Still warn immediately if clipboard currently holds a secret!
                    if cur_clip and self._can_emit("sec:clipboard_secret", now_ts):
                        alerts.append({"kind": "security_clipboard", "severity": "warning", "message": "Clipboard appears to contain a secret/API key."})
                else:
                    new_ports = sorted(cur_ports - self._sec_baseline["ports"])
                    new_runs = sorted(cur_runs - self._sec_baseline["runs"])
                    new_uns = sorted(cur_uns - self._sec_baseline["unsigned"])
                    if new_ports and self._can_emit(f"sec:ports:{','.join(new_ports[:3])}", now_ts):
                        alerts.append({"kind": "security_port", "severity": "warning", "message": f"New non-loopback listening port(s): {', '.join(new_ports[:5])}."})
                    if new_runs and self._can_emit(f"sec:run:{','.join(new_runs[:3])}", now_ts):
                        alerts.append({"kind": "security_startup", "severity": "warning", "message": f"New HKCU startup entry(ies): {', '.join(new_runs[:5])}."})
                    if new_uns and self._can_emit(f"sec:dl:{','.join(new_uns[:3])}", now_ts):
                        alerts.append({"kind": "security_download", "severity": "warning", "message": f"New unsigned/script download(s): {', '.join(new_uns[:5])}."})
                    if cur_clip and not self._sec_baseline["clipboard_secret"] and self._can_emit("sec:clipboard_secret", now_ts):
                        alerts.append({"kind": "security_clipboard", "severity": "warning", "message": "Clipboard appears to contain a secret/API key."})
                    self._sec_baseline = {"ports": cur_ports, "runs": cur_runs, "unsigned": cur_uns, "clipboard_secret": cur_clip}
            except Exception:
                pass

        # 3. Read-only Git workspace health transitions
        if check_git and self.workspace_roots:
            gf = git_fn or read_git_workspace_health
            for root in self.workspace_roots:
                try:
                    info = gf(root)
                    if not info.get("ok"):
                        continue
                    rkey = str(root)
                    state = (bool(info.get("clean")), int(info.get("dirty_count") or 0))
                    prev = self._git_baseline.get(rkey)
                    self._git_baseline[rkey] = state
                    if prev is not None and not state[0] and state[1] > prev[1]:
                        if self._can_emit(f"git:{rkey}:{state[1]}", now_ts):
                            alerts.append(
                                {
                                    "kind": "git_dirty",
                                    "severity": "info",
                                    "message": f"Git workspace `{info.get('branch')}` now has {state[1]} uncommitted change(s).",
                                }
                            )
                except Exception:
                    continue

        # 4. WebsiteMonitor active checks
        if check_websites and self.website_monitor is not None and hasattr(self.website_monitor, "list_sites"):
            try:
                for site in self.website_monitor.list_sites():
                    if site.get("paused"):
                        continue
                    sid = int(site.get("id") or 0)
                    res = self.website_monitor.check_site(sid)
                    if res.get("changed") and self._can_emit(f"site:{sid}:{res.get('content_hash', '')[:8]}", now_ts):
                        alerts.append(
                            {
                                "kind": "website_changed",
                                "severity": "info",
                                "message": f"Monitored site changed: {site.get('label') or site.get('url')}.",
                            }
                        )
            except Exception:
                pass

        if alerts:
            ts_iso = (now_dt or datetime.now(timezone.utc)).isoformat()
            for a in alerts:
                self._history.append({**a, "timestamp": ts_iso})
            self._history = self._history[-100:]
        return {"ok": True, "suppressed": False, "alerts": alerts, "count": len(alerts)}
