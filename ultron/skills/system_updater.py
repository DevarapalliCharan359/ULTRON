"""Windows 11 System Updater & Package Installer skill using winget, pip, and Windows Update."""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any


def _run_cmd(args: list[str], timeout: int = 120) -> tuple[int, str, str]:
    if not args:
        return 1, "", "Command arguments must be non-empty."
    safe_timeout = max(1, min(600, int(timeout)))
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=safe_timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def check_winget_updates() -> dict[str, Any]:
    """List available Windows application updates via winget (read-only)."""
    if not shutil.which("winget"):
        return {"ok": False, "message": "winget is not installed on this system."}
    code, out, err = _run_cmd(["winget", "upgrade", "--include-unknown"], timeout=60)
    output = out or err
    return {
        "ok": code == 0 or "No installed package" in output or "upgrades available" in output,
        "raw_output": output,
    }


def _is_valid_winget_arg(value: str, *, allow_empty: bool = False) -> bool:
    """Validate winget package queries/IDs and reject empty targets or CLI flag injection."""
    import re

    cleaned = value.strip()
    if not cleaned:
        return allow_empty
    if re.search(r"(?:^|\s)-", cleaned):
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9_.+:/@\-\s]{1,120}", cleaned))


def search_winget_package(query: str) -> dict[str, Any]:
    """Search winget catalog for a package."""
    if not _is_valid_winget_arg(query):
        return {"ok": False, "message": f"Invalid or unsafe winget search query: '{query}'."}
    if not shutil.which("winget"):
        return {"ok": False, "message": "winget is not installed on this system."}
    code, out, err = _run_cmd(["winget", "search", query.strip(), "--accept-source-agreements"], timeout=45)
    return {
        "ok": code == 0,
        "query": query.strip(),
        "raw_output": (out or err)[:4000],
    }


def install_winget_package(package_name_or_id: str) -> dict[str, Any]:
    """Install a package via winget."""
    if not _is_valid_winget_arg(package_name_or_id):
        return {"ok": False, "message": f"Invalid or unsafe winget package identifier: '{package_name_or_id}'."}
    if not shutil.which("winget"):
        return {"ok": False, "message": "winget is not installed on this system."}
    pkg = package_name_or_id.strip()
    code, out, err = _run_cmd(
        [
            "winget",
            "install",
            pkg,
            "--accept-package-agreements",
            "--accept-source-agreements",
        ],
        timeout=300,
    )
    return {
        "ok": code == 0,
        "package": pkg,
        "raw_output": (out or err)[-4000:],
    }


def upgrade_winget_packages(package_id: str = "") -> dict[str, Any]:
    """Upgrade one package or all packages via winget."""
    if not _is_valid_winget_arg(package_id, allow_empty=True):
        return {"ok": False, "message": f"Invalid or unsafe winget package identifier: '{package_id}'."}
    if not shutil.which("winget"):
        return {"ok": False, "message": "winget is not installed on this system."}
    pkg = package_id.strip()
    args = ["winget", "upgrade"]
    if pkg and pkg.lower() != "all":
        args.extend(["--id", pkg])
    else:
        args.append("--all")
    args.extend(["--accept-package-agreements", "--accept-source-agreements"])
    code, out, err = _run_cmd(args, timeout=600)
    return {
        "ok": code == 0,
        "target": pkg or "all",
        "raw_output": (out or err)[-4000:],
    }


def check_pip_outdated() -> dict[str, Any]:
    """Check outdated Python packages in the current environment."""
    code, out, err = _run_cmd([sys.executable, "-m", "pip", "list", "--outdated"], timeout=60)
    return {
        "ok": code == 0,
        "raw_output": (out or err)[:4000],
    }


def trigger_windows_update_scan() -> dict[str, Any]:
    """Trigger Windows 11 Update scan and open Windows Update settings."""
    code, out, err = _run_cmd(["UsoClient.exe", "StartInteractiveScan"], timeout=20)
    return {
        "ok": code == 0,
        "message": "Triggered Windows Update scan (UsoClient StartInteractiveScan)."
        if code == 0
        else f"Scan trigger returned code {code}: {err or out}",
    }
