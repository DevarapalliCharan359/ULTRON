<#
.SYNOPSIS
    Pre-checks/syncs Codex's workspace cleanly (when clean) and launches the installed OpenAI Codex app (or VS Code if -VSCode is passed).
#>
param(
    [switch]$SkipSync,
    [switch]$VSCode,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
$ws = $paths.CodexDir
if (-not (Test-Path -LiteralPath $ws -PathType Container)) {
    throw "Codex workspace directory not found: $ws"
}

if (-not $SkipSync) {
    try {
        Sync-FeatureWorkspace -AgentLabel "Codex" -WorkspacePath $ws -ExpectedBranch "feature/voice-ui" | Out-Null
    } catch {
        Write-Warning "Auto-sync skipped to protect workspace state: $_"
    }
}

try {
    Set-Clipboard -Value $ws
    Write-Host "Copied Codex workspace path to clipboard: $ws" -ForegroundColor DarkGray
} catch {}

if ($VSCode) {
    $codeCmd = Get-Command code.cmd, Code.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $codeCmd) { throw "VS Code executable not found in PATH." }
    Write-Host "Launching VS Code in Codex workspace: $ws" -ForegroundColor Cyan
    if (-not $DryRun) {
        Start-Process -FilePath $codeCmd.Source -ArgumentList "`"$ws`"" -WorkingDirectory $ws
    } else {
        Write-Host "[DryRun] Would execute: `"$($codeCmd.Source)`" `"$ws`"" -ForegroundColor DarkGray
    }
    exit 0
}

$pkg = Get-AppxPackage -Name "OpenAI.Codex" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $pkg) {
    $pkg = Get-AppxPackage -Name "OpenAI.Codex*" -ErrorAction SilentlyContinue | Where-Object { $_.Name -notlike "*PrimaryRuntime*" } | Select-Object -First 1
}
if (-not $pkg) {
    throw "OpenAI.Codex Store app was not detected. Re-run with -VSCode to open $ws in VS Code."
}

$appId = "shell:AppsFolder\$($pkg.PackageFamilyName)!App"
Write-Host "Launching OpenAI Codex Desktop App ($appId)..." -ForegroundColor Cyan
Write-Host "Select workspace folder in Codex: $ws" -ForegroundColor Yellow
if (-not $DryRun) {
    Start-Process -FilePath "explorer.exe" -ArgumentList $appId
} else {
    Write-Host "[DryRun] Would execute: explorer.exe $appId" -ForegroundColor DarkGray
}
