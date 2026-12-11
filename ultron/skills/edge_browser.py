"""Microsoft Edge profile browser integration for ULTRON."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import webbrowser
from pathlib import Path
from typing import Any

from ultron.config import WebConfig

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


def find_edge_executable(custom_path: str = "") -> str | None:
    """Locate msedge.exe on Windows 11."""
    if custom_path.strip() and Path(custom_path.strip()).is_file():
        return custom_path.strip()

    which_edge = shutil.which("msedge.exe") or shutil.which("msedge")
    if which_edge:
        return which_edge

    if winreg is not None:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(
                    root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
                ) as key:
                    val, _ = winreg.QueryValueEx(key, None)
                    if val and Path(val.strip('"')).is_file():
                        return val.strip('"')
            except OSError:
                continue

    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def split_edge_profile(profile_path: str) -> tuple[str, str]:
    """Split a full Edge profile path into (--user-data-dir, --profile-directory)."""
    raw = profile_path.strip().strip('"').strip("'")
    if not raw:
        return "", ""
    p = Path(os.path.expandvars(os.path.expanduser(raw)))
    leaf = p.name
    if (
        leaf.lower() == "default"
        or re.match(r"^profile\s*\d+$", leaf, re.IGNORECASE)
        or p.parent.name.lower() == "user data"
    ):
        return str(p.parent), leaf
    return str(p), "Default"


def open_url_in_edge(url: str, web_cfg: WebConfig) -> dict[str, Any]:
    """Open a validated URL in Microsoft Edge using the configured Edge profile."""
    from ultron.skills.web_agent import validate_url

    ok, safe_url, err = validate_url(url, web_cfg)
    if not ok:
        return {"ok": False, "url": url, "message": err}

    edge_exe = find_edge_executable(web_cfg.edge_executable) if web_cfg.use_edge_profile else None
    if edge_exe:
        cmd = [edge_exe]
        user_data_dir, profile_dir = split_edge_profile(web_cfg.edge_profile_path)
        if user_data_dir:
            cmd.append(f"--user-data-dir={user_data_dir}")
        if profile_dir:
            cmd.append(f"--profile-directory={profile_dir}")
        cmd.append(safe_url)
        try:
            subprocess.Popen(cmd)
            profile_note = f" (Edge profile: `{profile_dir}`)" if profile_dir else " (Microsoft Edge)"
            return {
                "ok": True,
                "browser": "edge",
                "url": safe_url,
                "profile_path": web_cfg.edge_profile_path,
                "message": f"Opened in Microsoft Edge{profile_note}: {safe_url}",
            }
        except OSError:
            pass

    webbrowser.open(safe_url)
    return {
        "ok": True,
        "browser": "default",
        "url": safe_url,
        "message": f"Opened URL in default browser: {safe_url}",
    }


def dump_dom_via_edge(url: str, web_cfg: WebConfig, timeout_sec: int = 18) -> tuple[bool, str, str]:
    """Render and dump DOM HTML via headless Microsoft Edge as a secure browser fallback."""
    from ultron.skills.web_agent import validate_url

    ok, safe_url, err = validate_url(url, web_cfg)
    if not ok:
        return False, "", err

    edge_exe = find_edge_executable(web_cfg.edge_executable)
    if not edge_exe:
        return False, "", "Microsoft Edge executable not found."

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    user_data_dir, profile_dir = split_edge_profile(web_cfg.edge_profile_path)

    # Try configured profile first; if Edge already holds the profile lock, use an isolated temp profile
    attempts: list[tuple[str, str, Path | None]] = []
    if user_data_dir:
        attempts.append((user_data_dir, profile_dir, None))
    tmp_dir = Path(tempfile.mkdtemp(prefix="ultron_edge_headless_"))
    attempts.append((str(tmp_dir), "Default", tmp_dir))

    try:
        for u_dir, p_dir, cleanup_dir in attempts:
            cmd = [
                edge_exe,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={u_dir}",
                f"--profile-directory={p_dir}",
                "--dump-dom",
                safe_url,
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_sec,
                    creationflags=creation_flags,
                )
                if proc.returncode == 0 and len(proc.stdout.strip()) > 120:
                    return True, proc.stdout, ""
            except (OSError, subprocess.SubprocessError):
                continue
            finally:
                if cleanup_dir is not None:
                    shutil.rmtree(cleanup_dir, ignore_errors=True)
        return False, "", "Microsoft Edge headless DOM fetch returned no content."
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def read_edge_history(web_cfg: WebConfig, limit: int = 12) -> dict[str, Any]:
    """Safely read recent browsing history from the configured Microsoft Edge profile."""
    import sqlite3

    prof = Path(os.path.expandvars(os.path.expanduser(web_cfg.edge_profile_path.strip())))
    hist_db = prof / "History"
    if not hist_db.is_file():
        return {"ok": False, "items": [], "message": f"Edge History database not found at `{hist_db}`."}

    fd, tmp_name = tempfile.mkstemp(suffix=".sqlite", prefix="ultron_edge_hist_")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copy2(hist_db, tmp_path)
        conn = sqlite3.connect(str(tmp_path))
        try:
            rows = conn.execute(
                "SELECT url, title, visit_count FROM urls WHERE title != '' ORDER BY last_visit_time DESC LIMIT ?",
                (limit,),
            ).fetchall()
        finally:
            conn.close()
        items = [{"url": r[0], "title": r[1], "visits": r[2]} for r in rows]
        if not items:
            return {"ok": True, "items": [], "message": "No recent Edge history entries found."}
        lines = [f"- **{it['title']}** ({it['url']})" for it in items]
        return {
            "ok": True,
            "items": items,
            "message": "**Recent Microsoft Edge Activity:**\n" + "\n".join(lines),
        }
    except Exception as exc:
        return {"ok": False, "items": [], "message": f"Could not read Edge history: {exc}"}
    finally:
        tmp_path.unlink(missing_ok=True)
