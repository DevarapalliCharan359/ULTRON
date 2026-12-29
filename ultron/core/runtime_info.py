"""Runtime version metadata and stale-code detection for minimized/background ULTRON processes."""

from __future__ import annotations

import hashlib
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _repo_root(override: Path | str | None = None) -> Path:
    if override is not None:
        return Path(override).resolve()
    return Path(__file__).resolve().parent.parent.parent


def read_git_head_sha(repo_root: Path | str | None = None) -> str:
    """Return short HEAD commit SHA from git if available, else empty string (never raises)."""
    root = _repo_root(repo_root)
    if not (root / ".git").exists():
        return ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return (proc.stdout or "").strip()[:16]
    except Exception:
        pass
    return ""


def compute_code_fingerprint(repo_root: Path | str | None = None) -> str:
    """Compute a lightweight SHA-256 fingerprint over ultron/**/*.py paths, sizes, and mtime_ns."""
    root = _repo_root(repo_root)
    pkg = root / "ultron"
    if not pkg.is_dir():
        return ""
    entries: list[str] = []
    for path in sorted(pkg.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            st = path.stat()
            rel = path.relative_to(root).as_posix()
            entries.append(f"{rel}|{st.st_size}|{st.st_mtime_ns}")
        except OSError:
            continue
    if not entries:
        return ""
    return hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()[:16]


class RuntimeVersionTracker:
    """Tracks startup commit/fingerprint and reports whether newer code exists on disk."""

    def __init__(self, repo_root: Path | str | None = None) -> None:
        self.repo_root = _repo_root(repo_root)
        self.pid = os.getpid()
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.running_commit = read_git_head_sha(self.repo_root)
        self.running_fingerprint = compute_code_fingerprint(self.repo_root)
        self._emitted_stale_for = ""

    def check_code_status(
        self,
        *,
        simulated_disk_commit: str | None = None,
        simulated_disk_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        """Compare running startup version against current disk commit/fingerprint."""
        disk_commit = (
            str(simulated_disk_commit).strip()[:16]
            if simulated_disk_commit is not None
            else read_git_head_sha(self.repo_root)
        )
        disk_fp = (
            str(simulated_disk_fingerprint).strip()[:16]
            if simulated_disk_fingerprint is not None
            else compute_code_fingerprint(self.repo_root)
        )
        commit_changed = bool(self.running_commit and disk_commit and disk_commit != self.running_commit)
        fp_changed = bool(self.running_fingerprint and disk_fp and disk_fp != self.running_fingerprint)
        stale = commit_changed or fp_changed
        if commit_changed and fp_changed:
            reason = f"On-disk commit ({disk_commit}) and source files changed since startup ({self.running_commit})."
        elif commit_changed:
            reason = f"On-disk commit changed from {self.running_commit} to {disk_commit}."
        elif fp_changed:
            reason = "Python source files under ultron/ were modified since process startup."
        else:
            reason = ""
        return {
            "pid": self.pid,
            "started_at": self.started_at,
            "running_commit": self.running_commit,
            "disk_commit": disk_commit,
            "running_fingerprint": self.running_fingerprint,
            "disk_fingerprint": disk_fp,
            "code_update_available": stale,
            "restart_recommended": stale,
            "restart_action": "restart_ultron_process" if stale else "",
            "reason": reason,
        }

    def emit_update_if_stale(
        self,
        event_bus: Any,
        *,
        simulated_disk_commit: str | None = None,
        simulated_disk_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        """Publish a non-intrusive status event payload once per detected stale revision."""
        status = self.check_code_status(
            simulated_disk_commit=simulated_disk_commit,
            simulated_disk_fingerprint=simulated_disk_fingerprint,
        )
        key = f"{status['disk_commit']}|{status['disk_fingerprint']}"
        if status["code_update_available"] and event_bus is not None and key != self._emitted_stale_for:
            self._emitted_stale_for = key
            try:
                event_bus.emit(
                    "code_update_available",
                    source="runtime_info",
                    payload={
                        "running_commit": status["running_commit"],
                        "disk_commit": status["disk_commit"],
                        "restart_recommended": True,
                        "reason": status["reason"],
                    },
                )
            except Exception:
                pass
        return status


_GLOBAL_TRACKER = RuntimeVersionTracker()


def get_runtime_tracker() -> RuntimeVersionTracker:
    return _GLOBAL_TRACKER
