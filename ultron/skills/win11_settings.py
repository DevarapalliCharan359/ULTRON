"""Windows 11 System Settings & Configuration skill: inspect and modify system state safely."""

from __future__ import annotations

import ctypes
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


def _run_cmd(args: list[str], timeout: int = 20) -> tuple[int, str, str]:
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


def _run_ps(script: str, timeout: int = 20) -> tuple[int, str, str]:
    return _run_cmd(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=timeout)


def get_theme_mode() -> dict[str, Any]:
    """Read current Windows 11 Dark/Light theme mode from HKCU Personalize."""
    if winreg is None:
        return {"ok": False, "message": "winreg unavailable."}
    subkey = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            apps, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            sys_t, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
        mode = "light" if apps == 1 else "dark"
        return {
            "ok": True,
            "mode": mode,
            "apps_light": bool(apps),
            "system_light": bool(sys_t),
            "message": f"Windows 11 theme is currently **{mode.title()} Mode**.",
        }
    except OSError as exc:
        return {"ok": False, "message": f"Could not read theme setting: {exc}"}


def set_theme_mode(dark: bool) -> dict[str, Any]:
    """Switch Windows 11 Dark/Light mode for apps and system UI."""
    if winreg is None:
        return {"ok": False, "message": "winreg unavailable."}
    val = 0 if dark else 1
    subkey = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, val)
            winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
        return {
            "ok": True,
            "mode": "dark" if dark else "light",
            "message": f"Switched Windows 11 theme to **{'Dark' if dark else 'Light'} Mode**.",
        }
    except OSError as exc:
        return {"ok": False, "message": f"Failed to change Windows theme: {exc}"}


def list_power_plans() -> dict[str, Any]:
    """List Windows power plans via powercfg."""
    code, out, err = _run_cmd(["powercfg", "/list"])
    return {
        "ok": code == 0,
        "raw_output": out or err,
        "message": f"**Windows Power Plans:**\n```\n{out or err}\n```",
    }


def set_power_plan(query: str) -> dict[str, Any]:
    """Activate a Windows power plan matching name or GUID."""
    code, out, err = _run_cmd(["powercfg", "/list"])
    if code != 0:
        return {"ok": False, "message": err or out}
    q = query.lower().strip()
    guid = ""
    plan_name = ""
    for line in out.splitlines():
        if "Power Scheme GUID:" in line and q in line.lower():
            parts = line.split("Power Scheme GUID:")[1].strip().split()
            if parts:
                guid = parts[0]
                plan_name = line.split("(", 1)[-1].rstrip(")* ") if "(" in line else guid
                break
    if not guid:
        return {"ok": False, "message": f"Could not find a power plan matching '{query}'."}
    c2, o2, e2 = _run_cmd(["powercfg", "/setactive", guid])
    if c2 != 0:
        return {"ok": False, "message": e2 or o2}
    return {"ok": True, "guid": guid, "message": f"Activated Windows power plan: **{plan_name}** (`{guid}`)."}


def power_action(action: str) -> dict[str, Any]:
    """Perform lock, sleep, restart, or shutdown on Windows 11."""
    act = action.lower().strip()
    if act == "lock":
        if os.name == "nt":
            ctypes.windll.user32.LockWorkStation()
            return {"ok": True, "message": "Workstation locked."}
        return {"ok": False, "message": "Windows only."}
    if act == "sleep":
        code, out, err = _run_cmd(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        return {"ok": code == 0, "message": "Putting PC to sleep." if code == 0 else (err or out)}
    if act == "restart":
        code, out, err = _run_cmd(["shutdown", "/r", "/t", "5"])
        return {"ok": code == 0, "message": "System restarting in 5 seconds." if code == 0 else (err or out)}
    if act == "shutdown":
        code, out, err = _run_cmd(["shutdown", "/s", "/t", "5"])
        return {"ok": code == 0, "message": "System shutting down in 5 seconds." if code == 0 else (err or out)}
    return {"ok": False, "message": f"Unsupported power action: '{action}'."}


def get_network_status() -> dict[str, Any]:
    """Return Wi-Fi interface info and active IP configuration."""
    _, wlan_out, _ = _run_cmd(["netsh", "wlan", "show", "interfaces"])
    _, ip_out, _ = _run_ps(
        "Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
        "Where-Object {$_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*'} | "
        "Select-Object InterfaceAlias, IPAddress | Format-Table -AutoSize | Out-String"
    )
    return {
        "ok": True,
        "message": f"**Network & Wi-Fi Status:**\n```\n{ip_out}\n{wlan_out[:1800]}\n```",
    }


def flush_dns() -> dict[str, Any]:
    """Flush the Windows DNS resolver cache."""
    code, out, err = _run_cmd(["ipconfig", "/flushdns"])
    return {"ok": code == 0, "message": out or err}


def wifi_control(action: str, ssid: str = "") -> dict[str, Any]:
    """Connect or disconnect Wi-Fi via netsh."""
    if action == "disconnect":
        code, out, err = _run_cmd(["netsh", "wlan", "disconnect"])
        return {"ok": code == 0, "message": out or err}
    if action == "connect" and ssid.strip():
        code, out, err = _run_cmd(["netsh", "wlan", "connect", f"name={ssid.strip()}"])
        return {"ok": code == 0, "message": out or err}
    return {"ok": False, "message": "Provide a valid Wi-Fi SSID or 'disconnect'."}


def list_services(query: str = "", limit: int = 25) -> dict[str, Any]:
    """List Windows services matching optional filter."""
    q = query.replace("'", "''").strip()
    where = f"| Where-Object {{ $_.Name -like '*{q}*' -or $_.DisplayName -like '*{q}*' }}" if q else ""
    ps = f"Get-Service {where} | Select-Object -First {limit} Name, Status, DisplayName | Format-Table -AutoSize | Out-String"
    code, out, err = _run_ps(ps)
    return {"ok": code == 0, "message": f"**Windows Services:**\n```\n{(out or err)[:3200]}\n```"}


def control_service(service_name: str, action: str) -> dict[str, Any]:
    """Start, stop, or restart a Windows service (may require elevation)."""
    svc = service_name.replace("'", "''").strip()
    act = action.lower().strip()
    cmd_map = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}
    if act not in cmd_map:
        return {"ok": False, "message": f"Unsupported service action '{action}'."}
    code, out, err = _run_ps(f"{cmd_map[act]} -Name '{svc}' -ErrorAction Stop")
    if code == 0:
        return {"ok": True, "message": f"Service `{svc}` {act}ed successfully."}
    return {"ok": False, "message": f"Could not {act} service `{svc}` (admin/UAC may be required): {err or out}"}


def terminate_process(target: str) -> dict[str, Any]:
    """Terminate a running process by PID or name (protects critical Windows system processes)."""
    protected = {"system", "idle", "csrss.exe", "wininit.exe", "winlogon.exe", "lsass.exe", "services.exe", "smss.exe", "explorer.exe"}
    cleaned = target.strip()
    killed: list[str] = []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = (proc.info.get("name") or "").lower()
            pid = int(proc.info["pid"])
            if name in protected:
                continue
            if (cleaned.isdigit() and pid == int(cleaned)) or (not cleaned.isdigit() and cleaned.lower() in name):
                proc.terminate()
                killed.append(f"{proc.info['name']} (PID {pid})")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if not killed:
        return {"ok": False, "message": f"No non-protected process matched '{target}' or access was denied."}
    return {"ok": True, "message": "Terminated: " + ", ".join(killed)}


def set_user_env_var(name: str, value: str) -> dict[str, Any]:
    """Persist a user-level environment variable in HKCU\\Environment."""
    if winreg is None:
        return {"ok": False, "message": "winreg unavailable."}
    var_name = name.strip()
    if not var_name:
        return {"ok": False, "message": "Environment variable name cannot be empty."}
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Environment") as key:
            winreg.SetValueEx(key, var_name, 0, winreg.REG_SZ, value)
        if os.name == "nt":
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 2000, None)
        return {"ok": True, "message": f"Set user environment variable `{var_name}`."}
    except OSError as exc:
        return {"ok": False, "message": f"Failed to set env var '{var_name}': {exc}"}


def get_clipboard() -> dict[str, Any]:
    """Read current Windows clipboard text via PowerShell."""
    code, out, err = _run_ps("Get-Clipboard -Raw")
    return {"ok": code == 0, "text": out, "message": f"**Clipboard:**\n```\n{out[:2000]}\n```" if code == 0 else err}


def set_clipboard(text: str) -> dict[str, Any]:
    """Write text to the Windows clipboard."""
    escaped = text.replace("'", "''")
    code, _, err = _run_ps(f"Set-Clipboard -Value '{escaped}'")
    return {"ok": code == 0, "message": "Copied text to clipboard." if code == 0 else err}


def capture_screenshot(output_dir: str | Path) -> dict[str, Any]:
    """Capture a desktop screenshot to output_dir/screenshots/."""
    try:
        from PIL import ImageGrab  # type: ignore

        shots_dir = Path(output_dir) / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = shots_dir / f"screen_{stamp}.png"
        img = ImageGrab.grab()
        img.save(dest)
        return {"ok": True, "file_path": str(dest), "message": f"Saved screenshot to `{dest}`."}
    except Exception as exc:
        return {"ok": False, "message": f"Screenshot failed: {exc}"}
