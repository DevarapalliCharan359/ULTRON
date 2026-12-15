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
    q = ("" if query is None else str(query)).lower().strip()
    if not q:
        return {"ok": False, "message": "Provide a non-empty power plan name or GUID."}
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
    if action == "connect":
        clean_ssid = ssid.strip()
        if not clean_ssid or any(ch in ssid for ch in ("\r", "\n", "\x00")):
            return {"ok": False, "message": "Invalid Wi-Fi SSID."}
        code, out, err = _run_cmd(["netsh", "wlan", "connect", f"name={clean_ssid}"])
        return {"ok": code == 0, "message": out or err}
    return {"ok": False, "message": "Provide a valid Wi-Fi SSID or 'disconnect'."}


def _validate_service_text(value: str, *, allow_empty: bool = False) -> str | None:
    """Return stripped service identifier/filter if safe, or None if invalid characters appear."""
    import re

    cleaned = value.replace("'", "''").strip()
    if not cleaned:
        return "" if allow_empty else None
    # Reject PowerShell metacharacters ($, ;, `, {, }, |, <, >, etc.) and quotes to block injection.
    if not re.fullmatch(r"[A-Za-z0-9_.\-\s]{1,80}", value.strip()):
        return None
    return cleaned


def list_services(query: str = "", limit: int = 25) -> dict[str, Any]:
    """List Windows services matching optional filter."""
    q = _validate_service_text(query, allow_empty=True)
    if q is None:
        return {"ok": False, "message": f"Invalid service filter query: '{query}'."}
    where = f"| Where-Object {{ $_.Name -like '*{q}*' -or $_.DisplayName -like '*{q}*' }}" if q else ""
    safe_lim = max(1, min(500, int(limit)))
    ps = f"Get-Service {where} | Select-Object -First {safe_lim} Name, Status, DisplayName | Format-Table -AutoSize | Out-String"
    code, out, err = _run_ps(ps)
    return {"ok": code == 0, "message": f"**Windows Services:**\n```\n{(out or err)[:3200]}\n```"}


def control_service(service_name: str, action: str) -> dict[str, Any]:
    """Start, stop, or restart a Windows service (may require elevation)."""
    svc = _validate_service_text(service_name, allow_empty=False)
    if svc is None or any(ch.isspace() for ch in svc):
        return {"ok": False, "message": f"Invalid service name '{service_name}'."}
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
    import os

    protected = {"system", "idle", "csrss.exe", "wininit.exe", "winlogon.exe", "lsass.exe", "services.exe", "smss.exe", "explorer.exe"}
    cleaned = target.strip()
    if not cleaned:
        return {"ok": False, "message": "Invalid target: provide a non-empty process name or PID to terminate."}
    self_pid = os.getpid()
    if cleaned.isdigit():
        target_pid = int(cleaned)
        if target_pid in {0, 4, self_pid}:
            return {"ok": False, "message": f"Refused: cannot terminate ULTRON's own process or kernel PID ({target_pid})."}
    elif len(cleaned) < 2:
        return {"ok": False, "message": f"Process filter '{cleaned}' is too short; provide at least 2 characters."}
    killed: list[str] = []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = (proc.info.get("name") or "").lower()
            pid = int(proc.info["pid"])
            if pid == self_pid or name in protected:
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
    import re

    if winreg is None:
        return {"ok": False, "message": "winreg unavailable."}
    var_name = name.strip()
    if not var_name:
        return {"ok": False, "message": "Environment variable name cannot be empty."}
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", var_name):
        return {"ok": False, "message": f"Invalid environment variable name '{var_name}'."}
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
    if text is None or not str(text):
        return {"ok": False, "message": "Provide text to copy to clipboard."}
    escaped = str(text).replace("'", "''")
    code, _, err = _run_ps(f"Set-Clipboard -Value '{escaped}'")
    return {"ok": code == 0, "message": "Copied text to clipboard." if code == 0 else err}


def capture_screenshot(output_dir: str | Path) -> dict[str, Any]:
    """Capture a desktop screenshot to output_dir/screenshots/."""
    try:
        from PIL import ImageGrab  # type: ignore

        shots_dir = Path(output_dir) / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        dest = shots_dir / f"screen_{stamp}.png"
        img = ImageGrab.grab()
        img.save(dest)
        return {"ok": True, "file_path": str(dest), "message": f"Saved screenshot to `{dest}`."}
    except Exception as exc:
        return {"ok": False, "message": f"Screenshot failed: {exc}"}


def media_control(action: str) -> dict[str, Any]:
    """Send Windows media playback virtual key (play_pause, next, prev, stop)."""
    if os.name != "nt":
        return {"ok": False, "message": "Windows only."}
    vk_map = {"play_pause": 0xB3, "play": 0xB3, "pause": 0xB3, "next": 0xB0, "prev": 0xB1, "previous": 0xB1, "stop": 0xB2}
    act = action.lower().strip()
    vk = vk_map.get(act)
    if vk is None:
        return {"ok": False, "message": f"Unsupported media control '{action}'."}
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)
    return {"ok": True, "message": f"Executed media control: **{act.replace('_', ' ')}**."}


def get_brightness() -> dict[str, Any]:
    """Read current Windows laptop/display brightness via WMI."""
    code, out, err = _run_ps(
        "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1).CurrentBrightness"
    )
    if code == 0 and out.strip().isdigit():
        val = int(out.strip())
        return {"ok": True, "brightness": val, "message": f"Screen brightness is currently **{val}%**."}
    return {"ok": False, "message": f"Could not query screen brightness (external monitors may not expose WMI DDC): {err or out}"}


def set_brightness(percent: int) -> dict[str, Any]:
    """Set Windows screen brightness (0..100) via WMI."""
    pct = max(0, min(100, int(percent)))
    code, out, err = _run_ps(
        f"$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop; "
        f"$m | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={pct}}} | Out-Null"
    )
    if code == 0:
        return {"ok": True, "brightness": pct, "message": f"Set screen brightness to **{pct}%**."}
    return {"ok": False, "message": f"Failed to set screen brightness: {err or out}"}


def list_open_windows(limit: int = 25) -> dict[str, Any]:
    """List visible top-level Windows 11 application windows."""
    if os.name != "nt":
        return {"ok": False, "windows": [], "message": "Windows only."}
    from ctypes import wintypes

    safe_limit = max(1, min(500, int(limit)))

    user32 = ctypes.windll.user32
    titles: list[dict[str, Any]] = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title and title not in {"Program Manager", "Settings", "Windows Input Experience"}:
            titles.append({"hwnd": hwnd, "title": title})
        return True

    user32.EnumWindows(enum_proc(_cb), 0)
    shown = titles[:safe_limit]
    lines = [f"- {w['title']}" for w in shown]
    return {
        "ok": True,
        "windows": shown,
        "message": "**Open Windows:**\n" + ("\n".join(lines) if lines else "- None found"),
    }


def focus_window(query: str) -> dict[str, Any]:
    """Bring a visible Windows application window matching query to the foreground."""
    if os.name != "nt":
        return {"ok": False, "message": "Windows only."}
    q = ("" if query is None else str(query)).lower().strip()
    if not q:
        return {"ok": False, "message": "Provide a non-empty window title or app name to focus."}
    res = list_open_windows(limit=60)
    for w in res.get("windows", []):
        if q in w["title"].lower():
            hwnd = int(w["hwnd"])
            user32 = ctypes.windll.user32
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return {"ok": True, "title": w["title"], "message": f"Focused window: **{w['title']}**."}
    return {"ok": False, "message": f"No open window matched '{query}'."}


def find_local_files(
    query: str, extra_dirs: list[str] | None = None, limit: int = 20
) -> dict[str, Any]:
    """Search Desktop, Documents, Downloads, and optional project directories for files matching query."""
    q = ("" if query is None else str(query)).lower().strip()
    if not q:
        return {"ok": False, "files": [], "message": "Provide a filename or search term."}
    safe_limit = max(1, min(500, int(limit)))
    roots = [
        Path.home() / "Desktop",
        Path.home() / "Documents",
        Path.home() / "Downloads",
    ]
    for d in extra_dirs or []:
        p = Path(d)
        if p.is_dir() and p not in roots:
            roots.append(p)

    skip_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__"}
    matches: list[str] = []
    for root in roots:
        if not root.is_dir():
            continue
        for p in root.rglob("*"):
            if len(matches) >= safe_limit:
                break
            try:
                if any(part.lower() in skip_dirs for part in p.parts):
                    continue
                if p.is_file() and q in p.name.lower():
                    matches.append(str(p))
            except OSError:
                continue
        if len(matches) >= safe_limit:
            break

    if not matches:
        return {"ok": True, "files": [], "message": f"No files matching `{query}` found in Desktop/Documents/Downloads."}
    return {
        "ok": True,
        "files": matches,
        "message": f"**Matching Files ({len(matches)}):**\n" + "\n".join(f"- `{m}`" for m in matches),
    }


def organize_downloads(downloads_dir: str | Path | None = None) -> dict[str, Any]:
    """Sort top-level files in Downloads into category subfolders safely (recording moves for undo)."""
    import shutil

    dl = Path(downloads_dir) if downloads_dir else (Path.home() / "Downloads")
    if not dl.is_dir():
        return {"ok": False, "message": f"Downloads folder not found: {dl}"}

    categories = {
        "Documents": {".pdf", ".docx", ".doc", ".txt", ".md", ".xlsx", ".xls", ".csv", ".pptx"},
        "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"},
        "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
        "Audio": {".mp3", ".wav", ".flac", ".m4a", ".aac"},
        "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
        "Installers": {".exe", ".msi", ".msix", ".bat"},
        "Code": {".py", ".js", ".ts", ".json", ".html", ".css", ".ps1", ".sql"},
    }
    moved = 0
    moves: list[dict[str, str]] = []
    for item in dl.iterdir():
        if not item.is_file() or item.name.startswith("."):
            continue
        if item.suffix.lower() in {".crdownload", ".part", ".tmp"}:
            continue
        ext = item.suffix.lower()
        dest_folder = "Other"
        for cat, exts in categories.items():
            if ext in exts:
                dest_folder = cat
                break
        target_dir = dl / dest_folder
        target_dir.mkdir(exist_ok=True)
        dest = target_dir / item.name
        if dest.exists():
            ts = int(item.stat().st_mtime)
            dest = target_dir / f"{item.stem}_{ts}{item.suffix}"
            suffix_idx = 1
            while dest.exists():
                dest = target_dir / f"{item.stem}_{ts}_{suffix_idx}{item.suffix}"
                suffix_idx += 1
        shutil.move(str(item), str(dest))
        moves.append({"src": str(item), "dst": str(dest)})
        moved += 1
    return {
        "ok": True,
        "moved": moved,
        "moves": moves,
        "message": f"Organized **{moved}** file(s) in `{dl}`.",
    }


def undo_downloads(moves: list[dict[str, str]]) -> dict[str, Any]:
    """Move files organized by organize_downloads back to their original paths."""
    import shutil

    reverted = 0
    for m in moves:
        if not isinstance(m, dict):
            continue
        raw_src = str(m.get("src", "")).strip()
        raw_dst = str(m.get("dst", "")).strip()
        if not raw_src or not raw_dst:
            continue
        src = Path(raw_src)
        dst = Path(raw_dst)
        if src.resolve() == dst.resolve():
            continue
        if dst.is_file() and not src.exists():
            src.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst), str(src))
            reverted += 1
    return {"ok": True, "reverted": reverted, "message": f"Moved {reverted} file(s) back to Downloads root."}


def ocr_image(image_path: str | Path) -> str:
    """Extract text from an image/screenshot using rapidocr or Windows 11 built-in OCR."""
    p = Path(image_path)
    if not p.is_file():
        return ""
    try:
        if p.stat().st_size == 0:
            return ""
    except OSError:
        return ""
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore

        engine = RapidOCR()
        result, _ = engine(str(p))
        if result:
            return "\n".join(str(line[1]) for line in result if len(line) > 1).strip()
    except Exception:
        pass

    if os.name == "nt":
        escaped = str(p).replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime\n"
            "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]\n"
            "function Await($WinRtTask, $ResultType) {\n"
            "  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)\n"
            "  $netTask = $asTask.Invoke($null, @($WinRtTask))\n"
            "  $netTask.Wait(-1) | Out-Null\n"
            "  $netTask.Result\n"
            "}\n"
            "[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null\n"
            "[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null\n"
            "[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null\n"
            f"$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped}')) ([Windows.Storage.StorageFile])\n"
            "$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])\n"
            "$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])\n"
            "$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])\n"
            "$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()\n"
            "$res = Await ($ocr.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])\n"
            "Write-Output $res.Text\n"
        )
        code, out, _ = _run_ps(ps, timeout=15)
        if code == 0 and out.strip():
            return out.strip()
    return ""
