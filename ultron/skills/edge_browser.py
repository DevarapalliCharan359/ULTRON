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

    opened_ok = bool(webbrowser.open(safe_url))
    return {
        "ok": opened_ok,
        "browser": "default",
        "url": safe_url,
        "message": (
            f"Opened URL in default browser: {safe_url}"
            if opened_ok
            else f"Could not open URL in default browser: {safe_url}"
        ),
    }


def dump_dom_via_edge(url: str, web_cfg: WebConfig, timeout_sec: int = 18) -> tuple[bool, str, str]:
    """Render and dump DOM HTML via headless Microsoft Edge as a secure browser fallback."""
    from ultron.skills.web_agent import validate_url

    timeout_sec = max(5, min(60, int(18 if timeout_sec is None else timeout_sec)))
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

    safe_limit = max(1, min(100, int(limit)))
    prof = Path(os.path.expandvars(os.path.expanduser(web_cfg.edge_profile_path.strip())))
    hist_db = prof / "History"
    if not hist_db.is_file() and (prof / "Default" / "History").is_file():
        hist_db = prof / "Default" / "History"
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
                (safe_limit,),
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


def _validate_cdp_port(port: Any) -> tuple[bool, int, str]:
    try:
        port_i = int(port)
    except (TypeError, ValueError):
        return False, 0, f"Invalid CDP port '{port}'."
    if not (1 <= port_i <= 65535):
        return False, port_i, f"Invalid CDP port {port_i}; must be between 1 and 65535."
    return True, port_i, ""


def list_edge_tabs_cdp(port: int = 9222) -> dict[str, Any]:
    """Query live open Microsoft Edge tabs when Edge is running with remote debugging."""
    import requests

    ok_p, port_i, p_err = _validate_cdp_port(port)
    if not ok_p:
        return {"ok": False, "tabs": [], "message": p_err}

    try:
        r = requests.get(f"http://127.0.0.1:{port_i}/json/list", timeout=1.5)
        if not r.ok:
            return {"ok": False, "tabs": [], "message": f"Edge CDP returned HTTP {r.status_code}."}
        raw = r.json()
        if not isinstance(raw, list):
            return {"ok": False, "tabs": [], "message": "Edge CDP returned unexpected non-list JSON."}
        tabs = [
            {"id": t.get("id", ""), "title": t.get("title", ""), "url": t.get("url", "")}
            for t in raw
            if isinstance(t, dict) and t.get("type") == "page" and t.get("url")
        ]
        if not tabs:
            return {"ok": True, "tabs": [], "message": "No active Edge browser tabs detected via CDP."}
        lines = [f"- **{t['title'] or 'Untitled'}** — {t['url']}" for t in tabs[:20]]
        return {"ok": True, "tabs": tabs, "message": "**Open Microsoft Edge Tabs:**\n" + "\n".join(lines)}
    except Exception:
        return {
            "ok": False,
            "tabs": [],
            "message": (
                f"Edge remote debugging is not active on port {port}. "
                "Say `open edge with debugging` to launch Microsoft Edge with live tab automation."
            ),
        }


def launch_edge_with_debugging(
    web_cfg: WebConfig, url: str = "https://www.google.com", port: int = 9222
) -> dict[str, Any]:
    """Launch Microsoft Edge with the user's profile and CDP debugging enabled."""
    from ultron.skills.web_agent import validate_url

    ok_p, port_i, p_err = _validate_cdp_port(port)
    if not ok_p:
        return {"ok": False, "message": p_err}
    ok, safe_url, err = validate_url(url, web_cfg)
    if not ok:
        return {"ok": False, "message": err}
    edge_exe = find_edge_executable(web_cfg.edge_executable)
    if not edge_exe:
        return {"ok": False, "message": "Microsoft Edge executable not found."}
    u_dir, p_dir = split_edge_profile(web_cfg.edge_profile_path)
    cmd = [edge_exe, f"--remote-debugging-port={port_i}"]
    if u_dir:
        cmd.append(f"--user-data-dir={u_dir}")
    if p_dir:
        cmd.append(f"--profile-directory={p_dir}")
    cmd.append(safe_url)
    try:
        subprocess.Popen(cmd)
        return {
            "ok": True,
            "port": port_i,
            "url": safe_url,
            "message": f"Launched Microsoft Edge with CDP debugging (port {port_i}): {safe_url}",
        }
    except OSError as exc:
        return {"ok": False, "message": f"Failed to launch Edge: {exc}"}


def automate_edge_action(
    target_url: str, web_cfg: WebConfig, extract_text: bool = True, cdp_port: int = 9222
) -> dict[str, Any]:
    """Interact with a validated HTTPS page via Playwright Edge (CDP or channel='msedge'), with HTTP fallback."""
    from ultron.skills.web_agent import fetch_webpage, validate_url

    ok, safe_url, err = validate_url(target_url, web_cfg)
    if not ok:
        return {"ok": False, "message": err}
    ok_p, port_i, p_err = _validate_cdp_port(cdp_port)
    if not ok_p:
        return {"ok": False, "url": safe_url, "message": p_err}

    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        with sync_playwright() as p:
            browser = None
            close_browser = False
            try:
                browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port_i}")
                ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                page = ctx.new_page()
            except Exception:
                close_browser = True
                browser = p.chromium.launch(channel="msedge", headless=False)
                page = browser.new_page()
            try:
                page.goto(safe_url, wait_until="domcontentloaded", timeout=20000)
                title = page.title()
                body = page.inner_text("body")[:3000] if extract_text else ""
                return {
                    "ok": True,
                    "url": page.url,
                    "title": title,
                    "text": body,
                    "message": f"**Edge Page Loaded:** {title} ({page.url})\n\n{body[:1200]}",
                }
            finally:
                if close_browser and browser is not None:
                    browser.close()
    except ImportError:
        opened = open_url_in_edge(safe_url, web_cfg)
        fetched = fetch_webpage(safe_url, web_cfg, max_chars=1200) if extract_text else {}
        summary = fetched.get("text", "") if fetched.get("ok") else ""
        return {
            "ok": bool(opened.get("ok")),
            "url": safe_url,
            "message": opened.get("message", "") + (f"\n\n{summary}" if summary else ""),
        }
    except Exception as exc:
        return {"ok": False, "url": safe_url, "message": f"Edge automation error: {exc}"}
