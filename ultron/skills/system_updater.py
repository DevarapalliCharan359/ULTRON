"""Windows 11 System Updater & Package Installer skill using winget, pip, and Windows Update."""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any


def _run_cmd(args: list[str], timeout: int = 120) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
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


def search_winget_package(query: str) -> dict[str, Any]:
    """Search winget catalog for a package."""
    if not shutil.which("winget"):
        return {"ok": False, "message": "winget is not installed on this system."}
    code, out, err = _run_cmd(["winget", "search", query, "--accept-source-agreements"], timeout=45)
    return {
        "ok": code == 0,
        "query": query,
        "raw_output": (out or err)[:4000],
    }


def install_winget_package(package_name_or_id: str) -> dict[str, Any]:
    """Install a package via winget."""
    if not shutil.which("winget"):
        return {"ok": False, "message": "winget is not installed on this system."}
    code, out, err = _run_cmd(
        [
            "winget",
            "install",
            package_name_or_id,
            "--accept-package-agreements",
            "--accept-source-agreements",
        ],
        timeout=300,
    )
    return {
        "ok": code == 0,
        "package": package_name_or_id,
        "raw_output": (out or err)[-4000:],
    }


def upgrade_winget_packages(package_id: str = "") -> dict[str, Any]:
    """Upgrade one package or all packages via winget."""
    if not shutil.which("winget"):
        return {"ok": False, "message": "winget is not installed on this system."}
    args = ["winget", "upgrade"]
    if package_id and package_id.lower() != "all":
        args.extend(["--id", package_id])
    else:
        args.append("--all")
    args.extend(["--accept-package-agreements", "--accept-source-agreements"])
    code, out, err = _run_cmd(args, timeout=600)
    return {
        "ok": code == 0,
        "target": package_id or "all",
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
