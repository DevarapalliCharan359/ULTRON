"""Self-Diagnostics, Predictive Diagnostics, Project Analyzer, Digital Environment Twin & Activity Store.

Designed for an HP Victus 15 (Ryzen 5 8645HS, Radeon 760M, 16 GB RAM) with lightweight on-demand
checks (zero heavy background polling loops) and strict privacy separation (no keystroke logging,
no passwords/credentials stored, explicit permission flags for screen contents vs window metadata).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:
    import psutil  # type: ignore
except ImportError:  # pragma: no cover
    psutil = None

from ultron.core.provider_verify import sanitize_log_text
from ultron.core.subconscious import _looks_like_secret


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


@dataclass
class DiagnosticItem:
    component: str
    severity: str  # ok|info|warning|critical
    category: str  # actual_problem|potential_risk|healthy
    summary: str
    possible_cause: str = ""
    recommended_fix: str = ""
    requires_approval: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _check_sqlite_integrity(db_path: str | Path) -> tuple[bool, str]:
    p = Path(db_path)
    if not p.exists():
        return True, "not_created_yet"
    try:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5.0)
        try:
            row = conn.execute("PRAGMA quick_check;").fetchone()
            res = str(row[0]) if row else "unknown"
            return res.lower() == "ok", res
        finally:
            conn.close()
    except Exception as exc:
        return False, sanitize_log_text(exc, 160)


class SelfDiagnosticEngine:
    """Runs safe, credential-free self-diagnostics across every ULTRON backend subsystem."""

    def __init__(
        self,
        *,
        config: Any = None,
        memory: Any = None,
        rag: Any = None,
        llm: Any = None,
        task_manager: Any = None,
        filesystem_tool: Any = None,
        voice: Any = None,
        request_logger: Any = None,
    ) -> None:
        self.config = config
        self.memory = memory
        self.rag = rag
        self.llm = llm
        self.task_manager = task_manager
        self.filesystem_tool = filesystem_tool
        self.voice = voice
        self.request_logger = request_logger

    def run_report(self) -> dict[str, Any]:
        """Inspect LLM, API logs, DBs, RAG, filesystem, voice, streaming, tasks, and system resources."""
        items: list[DiagnosticItem] = []

        # 1. LLM provider configuration (never expose API keys)
        ai_cfg = getattr(self.config, "ai", None)
        provider = str(getattr(ai_cfg, "provider", "unknown") or "unknown")
        model = str(getattr(ai_cfg, "model", "") or "")
        ready = False
        if self.llm is not None and hasattr(self.llm, "has_fast_llm"):
            try:
                ready = bool(self.llm.has_fast_llm())
            except Exception:
                ready = False
        items.append(
            DiagnosticItem(
                component="llm_connectivity",
                severity="ok" if ready else "warning",
                category="healthy" if ready else "actual_problem",
                summary=(
                    f"Primary provider '{provider}' ({model or 'default'}) is configured and ready."
                    if ready
                    else f"Primary provider '{provider}' is not ready (check API key or .env)."
                ),
                possible_cause="" if ready else "Missing/placeholder API key or unavailable provider config.",
                recommended_fix="" if ready else "Verify GROQ_API_KEY / provider settings in .env without committing secrets.",
            )
        )

        # 2. Recent API failures / rate limits
        if self.request_logger is not None and hasattr(self.request_logger, "recent"):
            try:
                logs = list(self.request_logger.recent(limit=30) or [])
                errs = [r for r in logs if not r.get("ok", True)]
                rl_count = sum(1 for r in errs if r.get("error_kind") == "rate_limit" or r.get("status_code") == 429)
                if len(errs) >= 5 or (logs and len(errs) / max(1, len(logs)) > 0.35):
                    items.append(
                        DiagnosticItem(
                            component="api_health",
                            severity="warning",
                            category="actual_problem",
                            summary=f"{len(errs)}/{len(logs)} recent API calls failed ({rl_count} rate-limited).",
                            possible_cause="Rate limits (HTTP 429), network drops, or model availability errors.",
                            recommended_fix="Check error kinds in /api/provider/logs or switch model profile temporarily.",
                            details={"total": len(logs), "errors": len(errs), "rate_limits": rl_count},
                        )
                    )
                else:
                    items.append(
                        DiagnosticItem(
                            component="api_health",
                            severity="ok",
                            category="healthy",
                            summary=f"API logs healthy ({len(errs)}/{len(logs)} failures in recent window).",
                            details={"total": len(logs), "errors": len(errs)},
                        )
                    )
            except Exception as exc:
                items.append(DiagnosticItem(component="api_health", severity="info", category="potential_risk", summary=f"Could not inspect API logs: {sanitize_log_text(exc)}"))

        # 3. Memory DB & RAG DB integrity
        for label, obj in (("memory_db", self.memory), ("rag_db", self.rag)):
            dbp = getattr(obj, "db_path", None) if obj is not None else None
            if dbp:
                ok, status = _check_sqlite_integrity(dbp)
                items.append(
                    DiagnosticItem(
                        component=label,
                        severity="ok" if ok else "critical",
                        category="healthy" if ok else "actual_problem",
                        summary=f"{label} quick_check: {status}",
                        possible_cause="" if ok else "SQLite corruption or disk I/O error.",
                        recommended_fix="" if ok else "Back up database file immediately before running recovery.",
                        requires_approval=(not ok),
                        details={"db_name": Path(dbp).name, "status": status},
                    )
                )

        # 4. Filesystem tool
        if self.filesystem_tool is not None:
            items.append(DiagnosticItem(component="filesystem_tool", severity="ok", category="healthy", summary="Permission-gated FilesystemTool is attached."))
        else:
            items.append(DiagnosticItem(component="filesystem_tool", severity="info", category="potential_risk", summary="FilesystemTool not attached in this runtime context."))

        # 5. Voice backend
        if self.voice is not None:
            vcfg = getattr(self.config, "voice", None)
            items.append(
                DiagnosticItem(
                    component="voice_backend",
                    severity="ok",
                    category="healthy",
                    summary=f"Voice backend initialized (speech_mode={getattr(vcfg, 'speech_mode', 'unknown')}).",
                )
            )
        else:
            items.append(DiagnosticItem(component="voice_backend", severity="info", category="healthy", summary="Voice backend not loaded (text-only/headless mode)."))

        # 6. Streaming config
        if ai_cfg is not None:
            ct = getattr(ai_cfg, "stream_connect_timeout_sec", None)
            rt = getattr(ai_cfg, "stream_read_timeout_sec", None)
            auto_c = getattr(ai_cfg, "auto_continue_truncated", None)
            items.append(
                DiagnosticItem(
                    component="streaming_config",
                    severity="ok",
                    category="healthy",
                    summary=f"Streaming configured (connect={ct}s, read={rt}s, auto_continue={auto_c}).",
                )
            )

        # 7. Persistent task failures
        if self.task_manager is not None:
            failed = self.task_manager.list_tasks(state="failed", limit=20)
            awaiting = self.task_manager.list_tasks(state="awaiting_approval", limit=20)
            if failed:
                items.append(
                    DiagnosticItem(
                        component="task_execution",
                        severity="warning",
                        category="actual_problem",
                        summary=f"{len(failed)} failed persistent task(s) and {len(awaiting)} awaiting approval.",
                        possible_cause="Tool errors, missing paths, or denied permissions.",
                        recommended_fix="Inspect failed task errors before retrying.",
                        details={"failed": len(failed), "awaiting_approval": len(awaiting)},
                    )
                )
            else:
                items.append(
                    DiagnosticItem(
                        component="task_execution",
                        severity="ok",
                        category="healthy",
                        summary=f"No failed persistent tasks ({len(awaiting)} awaiting approval).",
                    )
                )

        # 8. Local system resources (HP Victus 16 GB RAM aware)
        metrics = collect_system_metrics()
        ram_pct = float(metrics.get("ram_percent") or 0.0)
        free_gb = float(metrics.get("disk_free_gb") or 999.0)
        if ram_pct >= 88.0:
            items.append(
                DiagnosticItem(
                    component="system_memory",
                    severity="warning",
                    category="potential_risk",
                    summary=f"RAM pressure high ({ram_pct:.1f}% of {metrics.get('ram_total_gb', 0)} GB used).",
                    possible_cause="Heavy browser tabs, game launchers, or multiple IDE windows.",
                    recommended_fix="Close unused background apps before running large tasks.",
                )
            )
        else:
            items.append(
                DiagnosticItem(
                    component="system_memory",
                    severity="ok",
                    category="healthy",
                    summary=f"RAM healthy ({ram_pct:.1f}% of {metrics.get('ram_total_gb', 0)} GB used).",
                )
            )

        if free_gb < 15.0:
            items.append(
                DiagnosticItem(
                    component="system_storage",
                    severity="warning" if free_gb >= 5.0 else "critical",
                    category="actual_problem" if free_gb < 5.0 else "potential_risk",
                    summary=f"Low free storage ({free_gb:.1f} GB available on system drive).",
                    possible_cause="Large caches, temp files, downloads, or games.",
                    recommended_fix="Review large directories and approve cleanup before deleting files.",
                    requires_approval=True,
                )
            )
        else:
            items.append(
                DiagnosticItem(
                    component="system_storage",
                    severity="ok",
                    category="healthy",
                    summary=f"Storage healthy ({free_gb:.1f} GB free).",
                )
            )

        overall = "ok"
        if any(i.severity == "critical" for i in items):
            overall = "critical"
        elif any(i.severity == "warning" for i in items):
            overall = "warning"

        return {
            "ok": overall != "critical",
            "overall_status": overall,
            "timestamp": _utc_now(),
            "metrics": metrics,
            "items": [i.to_dict() for i in items],
        }


class PredictiveDiagnostics:
    """Separates actual active problems from emerging potential risks using logs and history."""

    def analyze(
        self,
        *,
        diagnostic_report: dict[str, Any] | None = None,
        api_logs: list[dict[str, Any]] | None = None,
        learning_events: list[dict[str, Any]] | None = None,
        recurring_errors: list[dict[str, Any]] | None = None,
        memory_pressure_pct: float | None = None,
        disk_free_gb: float | None = None,
    ) -> dict[str, Any]:
        actual_problems: list[dict[str, str]] = []
        potential_risks: list[dict[str, str]] = []

        if diagnostic_report:
            for item in diagnostic_report.get("items") or []:
                sev = item.get("severity")
                cat = item.get("category")
                if sev in {"warning", "critical"}:
                    entry = {
                        "component": str(item.get("component") or ""),
                        "severity": str(sev),
                        "message": str(item.get("summary") or ""),
                        "recommendation": str(item.get("recommended_fix") or ""),
                    }
                    if cat == "actual_problem":
                        actual_problems.append(entry)
                    else:
                        potential_risks.append(entry)

        if api_logs:
            recent = api_logs[-20:]
            latencies = [float(r.get("total_ms") or 0) for r in recent if r.get("ok") and r.get("total_ms")]
            if latencies and (sum(latencies) / len(latencies)) > 12000:
                potential_risks.append({
                    "component": "api_latency",
                    "severity": "warning",
                    "message": f"Average API response latency is elevated ({sum(latencies)/len(latencies)/1000:.1f}s).",
                    "recommendation": "Check network connection or route lighter prompts to a faster model tier.",
                })
            fail_429 = sum(1 for r in recent if r.get("status_code") == 429 or r.get("error_kind") == "rate_limit")
            if fail_429 >= 2:
                potential_risks.append({
                    "component": "api_rate_limit",
                    "severity": "warning",
                    "message": f"Detected {fail_429} recent HTTP 429 rate-limit hits.",
                    "recommendation": "Reduce parallel specialist/research calls briefly.",
                })

        if learning_events:
            err_events = [e for e in learning_events if str(e.get("status") or "") == "error"]
            if len(err_events) >= 3:
                potential_risks.append({
                    "component": "knowledge_ingestion",
                    "severity": "warning",
                    "message": f"{len(err_events)} recent learning/ingestion errors logged.",
                    "recommendation": "Inspect learning errors for unreadable PDFs or blocked paths.",
                })

        if recurring_errors:
            for e in recurring_errors[:5]:
                hits = int(e.get("hits") or 0)
                if hits >= 2:
                    actual_problems.append({
                        "component": "recurring_failure",
                        "severity": "warning",
                        "message": f"Repeated error ({hits}x): {str(e.get('signature') or e.get('error_text') or '')[:140]}",
                        "recommendation": str(e.get("resolution") or "Review prior resolution episode."),
                    })

        if memory_pressure_pct is not None and memory_pressure_pct >= 82.0:
            potential_risks.append({
                "component": "memory_trend",
                "severity": "warning",
                "message": f"Memory usage at {memory_pressure_pct:.1f}% approaching paging threshold on 16 GB RAM.",
                "recommendation": "Close idle Chromium/Electron tabs before heavy tasks.",
            })
        if disk_free_gb is not None and 5.0 <= disk_free_gb < 20.0:
            potential_risks.append({
                "component": "storage_trend",
                "severity": "info",
                "message": f"Free disk space is {disk_free_gb:.1f} GB; consider cleanup before large installs.",
                "recommendation": "Run storage analysis and preview candidates before deleting.",
            })

        return {
            "timestamp": _utc_now(),
            "actual_problems": actual_problems,
            "potential_risks": potential_risks,
            "summary": f"{len(actual_problems)} active problem(s), {len(potential_risks)} potential risk(s).",
        }


def collect_system_metrics() -> dict[str, Any]:
    """Collect lightweight one-shot Windows hardware/OS metrics without background polling."""
    data: dict[str, Any] = {
        "os": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python_version": platform.python_version(),
        "cpu_count_logical": os.cpu_count() or 0,
    }
    if psutil is not None:
        try:
            vm = psutil.virtual_memory()
            data["ram_total_gb"] = round(vm.total / (1024**3), 2)
            data["ram_available_gb"] = round(vm.available / (1024**3), 2)
            data["ram_percent"] = round(float(vm.percent), 1)
            data["cpu_percent"] = round(float(psutil.cpu_percent(interval=None)), 1)
        except Exception:
            pass
    try:
        sys_drive = os.environ.get("SystemDrive", "C:") + "\\"
        du = shutil.disk_usage(sys_drive)
        data["disk_drive"] = sys_drive
        data["disk_total_gb"] = round(du.total / (1024**3), 2)
        data["disk_free_gb"] = round(du.free / (1024**3), 2)
    except Exception:
        pass
    data["dev_tools"] = {
        tool: bool(shutil.which(tool))
        for tool in ("python", "git", "node", "npm", "code", "winget", "clang++")
    }
    return data


class ProjectAnalyzer:
    """Inspects approved local projects using actual files and Git state (never guesses)."""

    _IGNORE_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"})

    def inspect_project(self, root_path: str | Path, *, max_files: int = 400) -> dict[str, Any]:
        root = Path(root_path).expanduser()
        if not root.is_dir():
            return {"ok": False, "error": f"Project directory not found: {root}"}

        files: list[str] = []
        ext_counts: dict[str, int] = {}
        todo_items: list[dict[str, Any]] = []
        docs: list[str] = []
        configs: list[str] = []
        dependencies: list[str] = []

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in sorted(dirnames) if d not in self._IGNORE_DIRS]
            for fn in sorted(filenames):
                if len(files) >= max_files:
                    break
                full = Path(dirpath) / fn
                rel = str(full.relative_to(root)).replace("\\", "/")
                files.append(rel)
                ext = full.suffix.lower() or "(no_ext)"
                ext_counts[ext] = ext_counts.get(ext, 0) + 1
                low_name = fn.lower()
                if ext == ".md" or low_name in {"readme", "license"}:
                    docs.append(rel)
                if low_name in {"pyproject.toml", "requirements.txt", "package.json", "tsconfig.json", "cargo.toml", "go.mod", ".env.example"}:
                    configs.append(rel)
                if low_name == "requirements.txt":
                    try:
                        for ln in full.read_text(encoding="utf-8", errors="ignore").splitlines():
                            s = ln.strip()
                            if s and not s.startswith("#"):
                                dependencies.append(s[:80])
                    except Exception:
                        pass
                if low_name == "package.json":
                    try:
                        pkg = json.loads(full.read_text(encoding="utf-8", errors="ignore"))
                        for k in (pkg.get("dependencies") or {}).keys():
                            dependencies.append(str(k))
                    except Exception:
                        pass
                if ext in {".py", ".js", ".ts", ".ps1", ".md"} and len(todo_items) < 25 and full.stat().st_size < 200_000:
                    try:
                        for lineno, ln in enumerate(full.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                            if re.search(r"\b(?:TODO|FIXME|HACK|XXX)\b", ln):
                                todo_items.append({"file": rel, "line": lineno, "text": ln.strip()[:140]})
                                if len(todo_items) >= 25:
                                    break
                    except Exception:
                        pass

        git_info: dict[str, Any] = {"is_git": (root / ".git").exists()}
        if git_info["is_git"]:
            for key, args in (
                ("branch", ["git", "rev-parse", "--abbrev-ref", "HEAD"]),
                ("status", ["git", "status", "-sb"]),
                ("recent_commits", ["git", "log", "-n", "8", "--oneline"]),
            ):
                try:
                    proc = subprocess.run(
                        args,
                        cwd=str(root),
                        capture_output=True,
                        text=True,
                        timeout=6,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    if proc.returncode == 0:
                        git_info[key] = proc.stdout.strip()
                except Exception:
                    pass

        return {
            "ok": True,
            "name": root.name,
            "path": str(root.resolve()),
            "file_count": len(files),
            "truncated": len(files) >= max_files,
            "extensions": dict(sorted(ext_counts.items(), key=lambda x: x[1], reverse=True)[:12]),
            "docs": docs[:20],
            "configs": configs[:20],
            "dependencies": sorted(set(dependencies))[:40],
            "unfinished_markers": todo_items,
            "git": git_info,
        }


class DigitalEnvironmentTwin:
    """Inspectable, editable Digital Environment Twin & privacy-controlled activity log in SQLite."""

    def __init__(self, db_path: str | Path, *, activity_enabled: bool = True) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.activity_enabled = bool(activity_enabled)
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
                CREATE TABLE IF NOT EXISTS env_twin_nodes (
                    node_key TEXT PRIMARY KEY,
                    node_type TEXT NOT NULL,
                    label TEXT NOT NULL,
                    data_json TEXT DEFAULT '{}',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS activity_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    project_name TEXT DEFAULT '',
                    metadata_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                """
            )

    def upsert_node(self, node_key: str, node_type: str, label: str, data: dict[str, Any]) -> dict[str, Any]:
        raw = json.dumps(data, ensure_ascii=False, default=str)
        if _looks_like_secret(raw) or "[REDACTED]" in sanitize_log_text(raw, max_len=max(360, len(raw) + 16)):
            return {"ok": False, "error": "Refused to persist potential secret in environment twin."}
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO env_twin_nodes(node_key, node_type, label, data_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(node_key) DO UPDATE SET node_type=excluded.node_type, label=excluded.label,
                    data_json=excluded.data_json, updated_at=excluded.updated_at
                """,
                (node_key, node_type, label[:120], raw, now),
            )
        return {"ok": True, "node_key": node_key, "updated_at": now}

    def list_nodes(self, *, node_type: str = "") -> list[dict[str, Any]]:
        with self._connect() as conn:
            if node_type:
                rows = conn.execute("SELECT * FROM env_twin_nodes WHERE node_type=? ORDER BY updated_at DESC", (node_type,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM env_twin_nodes ORDER BY node_type, node_key").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                data = json.loads(r["data_json"] or "{}")
            except Exception:
                data = {}
            out.append({
                "node_key": str(r["node_key"]),
                "node_type": str(r["node_type"]),
                "label": str(r["label"]),
                "data": data,
                "updated_at": str(r["updated_at"]),
            })
        return out

    def delete_node(self, node_key: str) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM env_twin_nodes WHERE node_key=?", (node_key,))
        return {"ok": cur.rowcount > 0, "deleted": node_key}

    def refresh_hardware_node(self) -> dict[str, Any]:
        return self.upsert_node("hardware:local_pc", "hardware", "Local Windows Workstation", collect_system_metrics())

    def log_activity(
        self,
        category: str,
        summary: str,
        *,
        project_name: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record non-invasive project/task/app activity (never keystrokes or credentials)."""
        if not self.activity_enabled:
            return {"ok": False, "skipped": True, "reason": "activity_tracking_disabled"}
        clean_sum = sanitize_log_text(summary, 300)
        if _looks_like_secret(clean_sum) or "[REDACTED]" in sanitize_log_text(clean_sum, max_len=max(360, len(clean_sum) + 16)):
            return {"ok": False, "skipped": True, "reason": "secret_blocked"}
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO activity_log(category, summary, project_name, metadata_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (category[:40], clean_sum, project_name[:80], json.dumps(metadata or {}, ensure_ascii=False, default=str), now),
            )
        return {"ok": True, "id": int(cur.lastrowid), "created_at": now}

    def inspect_activity(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM activity_log ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        return [
            {
                "id": int(r["id"]),
                "category": str(r["category"]),
                "summary": str(r["summary"]),
                "project_name": str(r["project_name"]),
                "metadata": json.loads(r["metadata_json"] or "{}"),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]

    def clear_activity(self) -> dict[str, Any]:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM activity_log")
        return {"ok": True, "deleted": int(cur.rowcount)}


def diagnose_clipboard_or_screen(
    *,
    clipboard_text: str = "",
    image_path: str | Path | None = None,
    llm_router: Any = None,
    allow_screen_capture: bool = False,
) -> dict[str, Any]:
    """Diagnose an explicit user-supplied clipboard traceback or screenshot (never captures silently)."""
    from ultron.core.safety import redact_secrets

    raw_text = str(clipboard_text or "").strip()
    source = "clipboard"
    if not raw_text and image_path is not None:
        if not allow_screen_capture:
            return {
                "ok": False,
                "requires_permission": True,
                "error": "Image/screen diagnosis requires explicit permission or allow_screen_capture=True.",
            }
        img_p = Path(image_path).expanduser()
        if not img_p.is_file():
            return {"ok": False, "error": f"Image file not found: {img_p}"}
        source = "image"
        try:
            from ultron.skills import win11_settings

            ocr = win11_settings.ocr_image(img_p)
            if ocr.get("ok") and str(ocr.get("text") or "").strip():
                raw_text = str(ocr["text"]).strip()
        except Exception:
            raw_text = ""

    if not raw_text:
        return {"ok": False, "source": source, "error": "No readable text or traceback found to diagnose."}

    safe_res = redact_secrets(raw_text)
    safe_text = (safe_res[0] if isinstance(safe_res, tuple) else str(safe_res))[:8000]
    exc_type = ""
    file_ref = ""
    line_num = 0
    m_py = re.findall(r'File\s+"([^"]+)",\s+line\s+(\d+)', safe_text)
    if m_py:
        file_ref, line_str = m_py[-1]
        line_num = int(line_str)
    m_err = re.search(
        r"(?m)^([A-Za-z_][A-Za-z0-9_]*(?:Error|Exception|Warning)):\s*(.+)$",
        safe_text,
    )
    err_msg = ""
    if m_err:
        exc_type, err_msg = m_err.group(1), m_err.group(2).strip()[:240]

    fixes = {
        "ModuleNotFoundError": "Install the missing package into the active `.venv` or fix the import path.",
        "ImportError": "Verify the symbol name and circular imports in the referenced module.",
        "KeyError": "Use `.get(key, default)` or verify the key exists before indexing.",
        "AttributeError": "Check whether the object is `None` or has a different attribute name.",
        "TypeError": "Check argument counts/types passed to the failing call.",
        "FileNotFoundError": "Confirm the file path exists and check working directory / quotes for spaces.",
        "PermissionError": "Close processes holding the file lock or run with appropriate folder permissions.",
    }
    suggested_fix = fixes.get(exc_type, "Inspect the failing line and inputs, then reproduce with a minimal unit test.")
    summary = (
        f"{exc_type}: {err_msg}" if exc_type else "Captured text analyzed (no standard Python exception header detected)."
    )
    if file_ref:
        summary += f" (at `{Path(file_ref).name}:{line_num}`)"

    llm_note = ""
    if llm_router is not None and hasattr(llm_router, "generate") and exc_type:
        try:
            res = llm_router.generate(
                f"Diagnose this redacted error concisely (root cause + exact fix, no filler):\n\n{safe_text[:3000]}",
                system_prompt="You are ULTRON diagnosing an error snippet. Be sharp and concise.",
                temperature=0.1,
                max_tokens=400,
                background=True,
            )
            if getattr(res, "ok", False) and getattr(res, "text", ""):
                llm_note = str(res.text).strip()
        except Exception:
            llm_note = ""

    return {
        "ok": True,
        "source": source,
        "exception_type": exc_type,
        "error_message": err_msg,
        "file": file_ref,
        "line": line_num,
        "summary": summary,
        "suggested_fix": llm_note or suggested_fix,
        "redacted_preview": safe_text[:1200],
        "credentials_exposed": False,
    }


def get_active_window_context(
    *,
    include_clipboard: bool = False,
    include_edge_tab: bool = False,
    edge_cdp_port: int = 9222,
    include_screen_ocr: bool = False,
    permission_granted: bool = False,
    vision_engine: Any = None,
    max_clip_chars: int = 1200,
) -> dict[str, Any]:
    """Inspect the foreground window title/process safely without silent screenshots or keystroke logging."""
    from ultron.core.safety import redact_secrets

    title = ""
    pid = 0
    process_name = ""
    mem_mb = 0.0
    if os.name == "nt":
        try:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.strip()
                proc_pid = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_pid))
                pid = int(proc_pid.value or 0)
        except Exception:
            pass

    if pid > 0 and psutil is not None:
        try:
            proc = psutil.Process(pid)
            process_name = proc.name()
            mem_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
        except Exception:
            pass

    clip_preview = ""
    clip_redacted = False
    if include_clipboard:
        try:
            from ultron.skills import win11_settings

            clip = win11_settings.get_clipboard()
            if clip.get("ok") and str(clip.get("text") or "").strip():
                safe_res = redact_secrets(str(clip["text"]).strip())
                if isinstance(safe_res, tuple):
                    clip_preview, clip_redacted = safe_res[0][:max_clip_chars], bool(safe_res[1])
                else:
                    clip_preview = str(safe_res)[:max_clip_chars]
        except Exception:
            pass

    edge_tabs: list[dict[str, str]] = []
    edge_status = ""
    if include_edge_tab:
        try:
            from ultron.skills import edge_browser

            er = edge_browser.list_edge_tabs_cdp(port=int(edge_cdp_port or 9222))
            if er.get("ok"):
                edge_tabs = [
                    {"title": str(t.get("title") or "")[:120], "url": str(t.get("url") or "")[:300]}
                    for t in (er.get("tabs") or [])[:8]
                ]
                edge_status = "ready" if edge_tabs else "no_tabs"
            else:
                edge_status = str(er.get("message") or "unavailable")[:160]
        except Exception as exc:
            edge_status = type(exc).__name__

    screenshot_captured = False
    screen_summary = ""
    screen_had_secret = False
    screen_error = ""
    if include_screen_ocr:
        if not permission_granted:
            screen_error = "Screen capture requires explicit permission (permission_granted=True)."
        else:
            try:
                ve = vision_engine
                if ve is None:
                    from ultron.core.vision import VisionEngine

                    ve = VisionEngine(None, allow_screen=True)
                vres = ve.capture_and_analyze_screen(
                    "Summarize visible text, active UI context, or errors concisely.",
                    permission_granted=True,
                )
                if vres.get("ok"):
                    screenshot_captured = True
                    raw_s = str(vres.get("ocr_text") or vres.get("analysis") or "").strip()
                    safe_s = redact_secrets(raw_s)
                    if isinstance(safe_s, tuple):
                        screen_summary, screen_had_secret = safe_s[0][:max_clip_chars], bool(safe_s[1])
                    else:
                        screen_summary = str(safe_s)[:max_clip_chars]
                else:
                    screen_error = str(vres.get("error") or "capture_failed")[:200]
            except Exception as exc:
                screen_error = type(exc).__name__

    return {
        "ok": True,
        "window_title": title,
        "pid": pid,
        "process_name": process_name,
        "process_ram_mb": mem_mb,
        "clipboard_included": bool(include_clipboard and clip_preview),
        "clipboard_preview": clip_preview,
        "clipboard_had_secret": clip_redacted,
        "edge_tabs": edge_tabs,
        "edge_status": edge_status,
        "screenshot_captured": screenshot_captured,
        "screen_summary": screen_summary,
        "screen_had_secret": screen_had_secret,
        "screen_error": screen_error,
        "credentials_exposed": False,
    }


def get_hardware_telemetry(*, top_n: int = 5) -> dict[str, Any]:
    """Collect a lightweight on-demand CPU/RAM/Disk/Battery/GPU/Top-Process snapshot."""
    safe_n = max(1, min(12, int(top_n or 5)))
    cpu_pct = 0.0
    ram_used_gb = 0.0
    ram_total_gb = 0.0
    ram_pct = 0.0
    disk_free_gb = 0.0
    disk_pct = 0.0
    battery: dict[str, Any] = {}
    top_cpu: list[dict[str, Any]] = []
    top_ram: list[dict[str, Any]] = []

    if psutil is not None:
        try:
            cpu_pct = round(float(psutil.cpu_percent(interval=0.15)), 1)
            vm = psutil.virtual_memory()
            ram_used_gb = round(vm.used / (1024 ** 3), 2)
            ram_total_gb = round(vm.total / (1024 ** 3), 2)
            ram_pct = round(float(vm.percent), 1)
            disk_root = Path.home().anchor or "/"
            du = psutil.disk_usage(disk_root)
            disk_free_gb = round(du.free / (1024 ** 3), 1)
            disk_pct = round(float(du.percent), 1)
            bat = psutil.sensors_battery()
            if bat is not None:
                battery = {
                    "percent": round(float(bat.percent), 1),
                    "plugged_in": bool(bat.power_plugged),
                }
            procs: list[dict[str, Any]] = []
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
                try:
                    info = p.info
                    rss = getattr(info.get("memory_info"), "rss", 0) or 0
                    procs.append(
                        {
                            "pid": int(info.get("pid") or 0),
                            "name": str(info.get("name") or ""),
                            "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 1),
                            "ram_mb": round(rss / (1024 * 1024), 1),
                        }
                    )
                except Exception:
                    continue
            top_ram = sorted(procs, key=lambda x: x["ram_mb"], reverse=True)[:safe_n]
            top_cpu = sorted(procs, key=lambda x: x["cpu_percent"], reverse=True)[:safe_n]
        except Exception:
            pass

    gpu: dict[str, Any] = {"available": False}
    nvsmi = shutil.which("nvidia-smi")
    if nvsmi:
        try:
            proc = subprocess.run(
                [
                    nvsmi,
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            line = (proc.stdout or "").strip().splitlines()
            if proc.returncode == 0 and line:
                parts = [p.strip() for p in line[0].split(",")]
                if len(parts) >= 5:
                    gpu = {
                        "available": True,
                        "name": parts[0],
                        "util_percent": float(parts[1]),
                        "vram_used_mb": float(parts[2]),
                        "vram_total_mb": float(parts[3]),
                        "temp_c": float(parts[4]),
                    }
        except Exception as exc:
            gpu = {"available": False, "error": type(exc).__name__}

    warnings: list[str] = []
    if ram_pct >= 88.0:
        warnings.append(f"High RAM pressure ({ram_pct}%).")
    if cpu_pct >= 90.0:
        warnings.append(f"High CPU load ({cpu_pct}%).")
    if gpu.get("available") and float(gpu.get("temp_c") or 0.0) >= 85.0:
        warnings.append(f"High GPU temperature ({gpu['temp_c']} C).")
    if disk_free_gb and disk_free_gb < 15.0:
        warnings.append(f"Low disk free space ({disk_free_gb} GB).")

    return {
        "ok": True,
        "cpu_percent": cpu_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "ram_percent": ram_pct,
        "disk_free_gb": disk_free_gb,
        "disk_percent": disk_pct,
        "battery": battery,
        "gpu": gpu,
        "top_ram_processes": top_ram,
        "top_cpu_processes": top_cpu,
        "warnings": warnings,
    }


def run_security_watchdog(
    *,
    check_downloads: bool = True,
    max_downloads: int = 8,
    check_clipboard: bool = True,
) -> dict[str, Any]:
    """Read-only EDITH-style local security posture check (never deletes, blocks, or prints secrets)."""
    from ultron.core.safety import has_literal_secret

    exposed_ports: list[dict[str, Any]] = []
    if psutil is not None:
        try:
            for conn in psutil.net_connections(kind="inet"):
                if conn.status != "LISTEN" or not conn.laddr:
                    continue
                ip = str(getattr(conn.laddr, "ip", "") or "")
                if ip in {"127.0.0.1", "::1"}:
                    continue
                pname = ""
                if conn.pid:
                    try:
                        pname = psutil.Process(conn.pid).name()
                    except Exception:
                        pname = ""
                exposed_ports.append(
                    {
                        "ip": ip,
                        "port": int(getattr(conn.laddr, "port", 0) or 0),
                        "pid": int(conn.pid or 0),
                        "process": pname,
                    }
                )
        except Exception:
            pass
    exposed_ports = sorted(exposed_ports, key=lambda x: x["port"])[:20]

    startup_entries: list[dict[str, str]] = []
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                count = winreg.QueryInfoKey(key)[1]
                for i in range(min(count, 40)):
                    name, val, _ = winreg.EnumValue(key, i)
                    val_s = str(val or "")
                    startup_entries.append({"name": str(name), "command": val_s[:160]})
        except OSError:
            pass

    unsigned_downloads: list[dict[str, str]] = []
    checked_downloads = 0
    if check_downloads:
        dl_dir = Path.home() / "Downloads"
        if dl_dir.is_dir():
            exts = {".exe", ".msi", ".ps1", ".bat", ".cmd"}
            candidates = sorted(
                (p for p in dl_dir.iterdir() if p.is_file() and p.suffix.lower() in exts),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[: max(1, min(12, int(max_downloads or 8)))]
            if candidates:
                from ultron.skills.app_verifier import check_authenticode_signature

                for fp in candidates:
                    checked_downloads += 1
                    if fp.suffix.lower() in {".exe", ".msi"}:
                        sig = check_authenticode_signature(fp)
                        status = str(sig.get("status") or "Unknown")
                        if status.lower() != "valid":
                            unsigned_downloads.append({"file": fp.name, "signature": status})
                    else:
                        unsigned_downloads.append({"file": fp.name, "signature": "Script (manual review)"})

    clipboard_secret_warning = False
    if check_clipboard:
        try:
            from ultron.skills import win11_settings

            clip = win11_settings.get_clipboard()
            if clip.get("ok") and has_literal_secret(str(clip.get("text") or "")):
                clipboard_secret_warning = True
        except Exception:
            pass

    findings: list[str] = []
    if clipboard_secret_warning:
        findings.append("Clipboard currently appears to contain a literal API key or secret token.")
    if unsigned_downloads:
        findings.append(f"{len(unsigned_downloads)} recent Download executable(s)/script(s) lack a Valid Authenticode signature.")
    if exposed_ports:
        findings.append(f"{len(exposed_ports)} TCP port(s) listening on non-loopback interfaces.")

    return {
        "ok": True,
        "read_only": True,
        "overall": "attention" if findings else "clean",
        "exposed_ports": exposed_ports,
        "startup_entries": startup_entries,
        "downloads_checked": checked_downloads,
        "unsigned_downloads": unsigned_downloads,
        "clipboard_secret_warning": clipboard_secret_warning,
        "findings": findings,
        "credentials_exposed": False,
    }
