# Installs AutoHotkey (if missing), starts Ctrl+Alt+U listener, and adds it to Windows 11 Startup
$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$AhkCandidates = @(
    "$env:ProgramFiles\AutoHotkey\v2\AutoHotkey64.exe",
    "$env:ProgramFiles\AutoHotkey\v2\AutoHotkey32.exe",
    "$env:ProgramFiles\AutoHotkey\UX\AutoHotkeyUX.exe",
    "$env:ProgramFiles\AutoHotkey\AutoHotkey.exe",
    "${env:ProgramFiles(x86)}\AutoHotkey\AutoHotkey.exe"
)

$AhkExe = $AhkCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $AhkExe) {
    $cmd = Get-Command AutoHotkey64.exe, AutoHotkey.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { $AhkExe = $cmd.Source }
}

if (-not $AhkExe) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "AutoHotkey is not installed and winget was not found. Install AutoHotkey v2 from https://www.autohotkey.com/ and run this script again."
    }
    Write-Host "Installing AutoHotkey v2 via winget..." -ForegroundColor Cyan
    winget install -e --id AutoHotkey.AutoHotkey --accept-package-agreements --accept-source-agreements
    $AhkExe = $AhkCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}

if (-not $AhkExe) {
    throw "AutoHotkey executable not found after installation. Open a new PowerShell window and retry."
}

$VerInfo = (Get-Item $AhkExe).VersionInfo.ProductVersion
$IsV1 = $VerInfo -like "1.*"
$AhkScript = if ($IsV1) {
    Join-Path $ProjectRoot "scripts\ultron_hotkey_v1.ahk"
} else {
    Join-Path $ProjectRoot "scripts\ultron_hotkey.ahk"
}

# Create Startup shortcut so Ctrl+Alt+U works automatically after reboot
$StartupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
$ShortcutPath = Join-Path $StartupDir "ULTRON_Hotkey.lnk"
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $AhkExe
$Shortcut.Arguments = "`"$AhkScript`""
$Shortcut.WorkingDirectory = $ProjectRoot
$Shortcut.Description = "ULTRON AI Butler Ctrl+Alt+U Global Hotkey"
$Shortcut.Save()

# Start the hotkey script now
Start-Process -FilePath $AhkExe -ArgumentList "`"$AhkScript`"" -WorkingDirectory $ProjectRoot
Write-Host "AutoHotkey Ctrl+Alt+U active! Startup shortcut saved at: $ShortcutPath" -ForegroundColor Green
