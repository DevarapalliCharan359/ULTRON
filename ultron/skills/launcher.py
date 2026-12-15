"""Windows 11 launcher skill: open apps, files, folders, URLs, and Settings."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import webbrowser
from pathlib import Path
from typing import Any

from ultron.config import WebConfig

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

WINDOWS_SETTINGS_URIS: dict[str, str] = {
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "windows update": "ms-settings:windowsupdate",
    "update": "ms-settings:windowsupdate",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "wi-fi": "ms-settings:network-wifi",
    "network": "ms-settings:network-status",
    "storage": "ms-settings:storagesense",
    "apps": "ms-settings:appsfeatures",
    "installed apps": "ms-settings:appsfeatures",
    "privacy": "ms-settings:privacy",
    "battery": "ms-settings:batterysaver",
    "power": "ms-settings:powersleep",
    "accounts": "ms-settings:accounts",
    "startup": "ms-settings:startupapps",
    "default apps": "ms-settings:defaultapps",
    "system": "ms-settings:about",
    "microphone": "ms-settings:privacy-microphone",
    "camera": "ms-settings:privacy-webcam",
    "night light": "ms-settings:nightlight",
    "colors": "ms-settings:colors",
    "personalization": "ms-settings:personalization",
    "taskbar": "ms-settings:taskbar",
    "mouse": "ms-settings:mousetouchpad",
    "keyboard": "ms-settings:keyboard",
    "vpn": "ms-settings:network-vpn",
    "proxy": "ms-settings:network-proxy",
    "notifications": "ms-settings:notifications",
    "gaming": "ms-settings:gaming-gamemode",
    "recovery": "ms-settings:recovery",
    "audio": "ms-settings:sound",
}

BUILTIN_APP_ALIASES: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "mspaint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "cmd": ["cmd.exe"],
    "command prompt": ["cmd.exe"],
    "powershell": ["powershell.exe"],
    "terminal": ["wt.exe", "powershell.exe"],
    "windows terminal": ["wt.exe", "powershell.exe"],
    "task manager": ["taskmgr.exe"],
    "taskmgr": ["taskmgr.exe"],
    "control panel": ["control.exe"],
    "snipping tool": ["SnippingTool.exe"],
    "device manager": ["devmgmt.msc"],
    "registry editor": ["regedit.exe"],
    "chrome": ["chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
    "google chrome": ["chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
    "brave": ["brave.exe", r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"],
    "edge": ["msedge.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"],
    "microsoft edge": ["msedge.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"],
    "vscode": ["code.cmd", "Code.exe"],
    "vs code": ["code.cmd", "Code.exe"],
    "visual studio code": ["code.cmd", "Code.exe"],
}

COMMON_WEBSITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "outlook": "https://outlook.live.com",
}


def _lookup_app_paths_registry(exe_name: str) -> str | None:
    """Look up an executable in Windows App Paths registry keys."""
    if winreg is None:
        return None
    names = [exe_name] if exe_name.lower().endswith(".exe") else [f"{exe_name}.exe", exe_name]
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for name in names:
            subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}"
            try:
                with winreg.OpenKey(root, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, None)
                    if val and Path(val.strip('"')).exists():
                        return val.strip('"')
            except OSError:
                continue
    return None


def _search_start_menu_shortcut(query: str) -> Path | None:
    """Find a matching Start Menu .lnk shortcut by fuzzy substring match."""
    q = query.lower().strip()
    if not q:
        return None
    dirs = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs",
        Path(os.environ.get("APPDATA", ""))
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs",
    ]
    exact: Path | None = None
    partial: Path | None = None
    for root in dirs:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            stem = lnk.stem.lower()
            if stem == q:
                exact = lnk
                break
            if q in stem and partial is None:
                partial = lnk
        if exact is not None:
            break
    return exact or partial


def resolve_target(target: str) -> tuple[str, str]:
    """Classify and resolve a user target into (kind, resolved_value)."""
    raw = ("" if target is None else str(target)).strip().strip('"').strip("'")
    lowered = raw.lower()
    if not raw:
        return ("unknown", "")

    if lowered in WINDOWS_SETTINGS_URIS:
        return ("settings", WINDOWS_SETTINGS_URIS[lowered])

    if re.match(r"^ms-settings:[a-z0-9-]*$", lowered):
        return ("settings", raw)

    if re.match(r"^(?:ms-[a-z0-9-]+|search-ms|shell|javascript|vbscript|data|hcp|ftp|file|smb|ldap|view-source|telnet):", lowered):
        return ("blocked", raw)

    if re.match(r"^https?://", lowered):
        return ("url", raw)

    if lowered in COMMON_WEBSITES:
        return ("url", COMMON_WEBSITES[lowered])

    if re.match(r"^[a-z0-9.-]+\.(com|org|net|io|dev|ai|in|edu|gov|app|tv|me|gg|co|uk|de|fr|info|biz|us|ca|au|xyz)(/.*)?$", lowered):
        return ("url", f"https://{raw}")

    expanded = os.path.expandvars(os.path.expanduser(raw))
    p = Path(expanded)
    if p.exists():
        return ("path", str(p))

    # Special well-known folders
    special_folders = {
        "downloads": Path.home() / "Downloads",
        "documents": Path.home() / "Documents",
        "desktop": Path.home() / "Desktop",
        "pictures": Path.home() / "Pictures",
        "music": Path.home() / "Music",
        "videos": Path.home() / "Videos",
    }
    if lowered in special_folders and special_folders[lowered].exists():
        return ("path", str(special_folders[lowered]))

    if lowered in BUILTIN_APP_ALIASES:
        for candidate in BUILTIN_APP_ALIASES[lowered]:
            if Path(candidate).exists():
                return ("app", candidate)
            found = shutil.which(candidate)
            if found:
                return ("app", found)
            reg_found = _lookup_app_paths_registry(candidate)
            if reg_found:
                return ("app", reg_found)

    which_match = shutil.which(raw) or shutil.which(f"{raw}.exe")
    if which_match:
        return ("app", which_match)

    reg_match = _lookup_app_paths_registry(raw)
    if reg_match:
        return ("app", reg_match)

    lnk_match = _search_start_menu_shortcut(raw)
    if lnk_match:
        return ("shortcut", str(lnk_match))

    return ("unknown", raw)


def open_target(target: str, web_cfg: WebConfig | None = None) -> dict[str, Any]:
    """Open an application, file, folder, URL (via Edge profile), or Windows 11 Settings page."""
    kind, resolved = resolve_target(target)
    if kind == "blocked":
        return {
            "ok": False,
            "kind": kind,
            "target": target,
            "message": f"Blocked potentially unsafe Windows protocol handler URI: '{target}'.",
        }
    if kind == "unknown":
        return {
            "ok": False,
            "kind": kind,
            "target": target,
            "message": f"Could not find '{target}' as an installed app, Start Menu shortcut, file, folder, or URL.",
        }

    cfg = web_cfg or WebConfig()
    try:
        if kind == "settings":
            os.startfile(resolved)  # type: ignore[attr-defined]
        elif kind == "url":
            if cfg.use_edge_profile:
                from ultron.skills.edge_browser import open_url_in_edge

                return open_url_in_edge(resolved, cfg)
            from ultron.skills.web_agent import validate_url

            ok_url, safe_url, err_url = validate_url(resolved, cfg)
            if not ok_url:
                return {"ok": False, "kind": kind, "target": target, "resolved": resolved, "message": err_url}
            resolved = safe_url
            if not webbrowser.open(safe_url):
                return {"ok": False, "kind": kind, "target": target, "resolved": resolved, "message": f"Could not open URL in browser: {safe_url}"}
        elif kind in ("path", "shortcut"):
            os.startfile(resolved)  # type: ignore[attr-defined]
        else:
            if resolved.lower().endswith("msedge.exe") and cfg.use_edge_profile:
                from ultron.skills.edge_browser import split_edge_profile

                u_dir, p_dir = split_edge_profile(cfg.edge_profile_path)
                cmd = [resolved]
                if u_dir:
                    cmd.append(f"--user-data-dir={u_dir}")
                if p_dir:
                    cmd.append(f"--profile-directory={p_dir}")
                subprocess.Popen(cmd)
            elif resolved.lower().endswith((".cmd", ".bat")):
                subprocess.Popen(
                    ["cmd", "/c", resolved],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                subprocess.Popen([resolved])
        return {
            "ok": True,
            "kind": kind,
            "target": target,
            "resolved": resolved,
            "message": f"Opened {kind}: {resolved}",
        }
    except OSError as exc:
        return {
            "ok": False,
            "kind": kind,
            "target": target,
            "resolved": resolved,
            "message": f"Failed to open '{resolved}': {exc}",
        }
