<#
.SYNOPSIS
    Pre-checks/syncs Antigravity's workspace cleanly (when clean) and launches Antigravity IDE directly in workspaces\ultron-antigravity.
#>
param(
    [switch]$SkipSync,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
$ws = $paths.AntigravityDir
if (-not (Test-Path -LiteralPath $ws -PathType Container)) {
    throw "Antigravity workspace directory not found: $ws"
}

if (-not $SkipSync) {
    try {
        Sync-FeatureWorkspace -AgentLabel "Antigravity" -WorkspacePath $ws -ExpectedBranch "feature/llm-improvements" | Out-Null
    } catch {
        Write-Warning "Auto-sync skipped to protect workspace state: $_"
    }
}

$exe = @(
    "$env:LOCALAPPDATA\Programs\antigravity\Antigravity.exe"
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1

if (-not $exe) {
    $cmd = Get-Command Antigravity.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { $exe = $cmd.Source }
}

if (-not $exe) {
    throw "Antigravity executable not found at $env:LOCALAPPDATA\Programs\antigravity\Antigravity.exe."
}

Write-Host "Launching Antigravity IDE in: $ws" -ForegroundColor Cyan
if (-not $DryRun) {
    Start-Process -FilePath $exe -ArgumentList "`"$ws`"" -WorkingDirectory $ws
} else {
    Write-Host "[DryRun] Would execute: `"$exe`" `"$ws`"" -ForegroundColor DarkGray
}
