"""Windows 11 App Verification skill: registry, processes, hashes, and Authenticode signatures."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import psutil

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


def list_installed_apps(filter_query: str = "", limit: int = 40) -> list[dict[str, str]]:
    """Query Windows Registry Uninstall keys for installed applications."""
    if winreg is None:
        return []

    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    q = filter_query.lower().strip()
    seen: set[str] = set()
    apps: list[dict[str, str]] = []

    for hkey, subkey_path in roots:
        try:
            with winreg.OpenKey(hkey, subkey_path) as key:
                count = winreg.QueryInfoKey(key)[0]
                for idx in range(count):
                    try:
                        sub_name = winreg.EnumKey(key, idx)
                        with winreg.OpenKey(key, sub_name) as sub:
                            name = _read_reg_str(sub, "DisplayName")
                            if not name or name in seen:
                                continue
                            if q and q not in name.lower():
                                continue
                            seen.add(name)
                            apps.append(
                                {
                                    "name": name,
                                    "version": _read_reg_str(sub, "DisplayVersion") or "unknown",
                                    "publisher": _read_reg_str(sub, "Publisher") or "unknown",
                                    "install_location": _read_reg_str(sub, "InstallLocation") or "",
                                }
                            )
                    except OSError:
                        continue
        except OSError:
            continue

    apps.sort(key=lambda item: item["name"].lower())
    safe_lim = max(1, min(1000, int(limit)))
    return apps[:safe_lim]


def _read_reg_str(key: Any, value_name: str) -> str:
    try:
        val, _ = winreg.QueryValueEx(key, value_name)
        return str(val).strip() if val else ""
    except OSError:
        return ""


def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest for an executable or binary."""
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_authenticode_signature(file_path: Path) -> dict[str, str]:
    """Check Windows Authenticode digital signature status using PowerShell."""
    escaped = str(file_path).replace("'", "''")
    ps = (
        f"$sig = Get-AuthenticodeSignature -LiteralPath '{escaped}'; "
        "$obj = @{ Status = [string]$sig.Status; "
        "Signer = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { '' }; "
        "StatusMessage = [string]$sig.StatusMessage }; "
        "$obj | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout.strip())
            if not isinstance(data, dict):
                return {"status": "Error", "signer": "", "message": "Unexpected non-object Authenticode JSON."}
            return {
                "status": str(data.get("Status", "Unknown")),
                "signer": str(data.get("Signer", "")),
                "message": str(data.get("StatusMessage", "")),
            }
    except (OSError, subprocess.SubprocessError, ValueError, TypeError) as exc:
        return {"status": "Error", "signer": "", "message": str(exc)}
    return {"status": "Unknown", "signer": "", "message": ""}


def find_running_processes(query: str) -> list[dict[str, Any]]:
    """Find running processes matching query by name or executable path."""
    q = query.lower().strip()
    if not q:
        return []
    matches: list[dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "exe", "memory_info", "status"]):
        try:
            info = proc.info
            name = (info.get("name") or "").lower()
            exe = (info.get("exe") or "").lower()
            if q in name or (exe and q in exe):
                mem_mb = round((info["memory_info"].rss / (1024 * 1024)), 1) if info.get("memory_info") else 0.0
                matches.append(
                    {
                        "pid": info["pid"],
                        "name": info.get("name"),
                        "exe": info.get("exe") or "",
                        "memory_mb": mem_mb,
                        "status": info.get("status") or "",
                    }
                )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return matches


def verify_app(target: str) -> dict[str, Any]:
    """Verify an application: installation, running processes, SHA-256 hash, and Authenticode signature."""
    if not target or not isinstance(target, str) or not target.strip():
        return {"ok": False, "message": "Target application name or path is required."}
    cleaned = target.strip().strip('"').strip("'")
    if not cleaned:
        return {
            "ok": False,
            "target": "",
            "installed_matches": [],
            "running_processes": [],
            "executable_path": "",
            "sha256": "",
            "authenticode": {},
            "message": "Provide a non-empty application name or executable path to verify.",
        }
    installed = list_installed_apps(filter_query=cleaned, limit=10)
    running = find_running_processes(cleaned)

    exe_path: Path | None = None
    candidate = Path(cleaned)
    if candidate.is_file():
        exe_path = candidate
    else:
        which_path = shutil.which(cleaned) or shutil.which(f"{cleaned}.exe")
        if which_path:
            exe_path = Path(which_path)
        elif running and running[0].get("exe"):
            p = Path(running[0]["exe"])
            if p.is_file():
                exe_path = p

    sha256 = ""
    signature: dict[str, str] = {}
    if exe_path and exe_path.is_file():
        try:
            sha256 = compute_sha256(exe_path)
        except OSError:
            sha256 = "unreadable"
        if exe_path.suffix.lower() in {".exe", ".dll", ".msi", ".ps1", ".sys"}:
            signature = check_authenticode_signature(exe_path)

    verified = bool(installed or running or (exe_path and exe_path.exists()))
    return {
        "ok": verified,
        "target": cleaned,
        "installed_matches": installed,
        "running_processes": running,
        "executable_path": str(exe_path) if exe_path else "",
        "sha256": sha256,
        "authenticode": signature,
    }


def system_health_snapshot() -> dict[str, Any]:
    """Return a concise Windows 11 system health & resource verification snapshot."""
    import os

    cpu = psutil.cpu_percent(interval=0.4)
    mem = psutil.virtual_memory()
    sys_drive = (os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else "/"
    disk = psutil.disk_usage(sys_drive)
    top_procs = []
    for proc in sorted(
        psutil.process_iter(["pid", "name", "memory_info"]),
        key=lambda p: p.info["memory_info"].rss if p.info.get("memory_info") else 0,
        reverse=True,
    )[:6]:
        try:
            rss_mb = round(proc.info["memory_info"].rss / (1024 * 1024), 1)
            top_procs.append({"pid": proc.info["pid"], "name": proc.info["name"], "memory_mb": rss_mb})
        except (psutil.NoSuchProcess, psutil.AccessDenied, TypeError):
            continue

    return {
        "ok": True,
        "drive": sys_drive.rstrip("\\") if os.name == "nt" else "/",
        "cpu_percent": cpu,
        "ram_used_gb": round(mem.used / (1024**3), 2),
        "ram_total_gb": round(mem.total / (1024**3), 2),
        "ram_percent": mem.percent,
        "c_free_gb": round(disk.free / (1024**3), 2),
        "c_total_gb": round(disk.total / (1024**3), 2),
        "top_memory_processes": top_procs,
    }
