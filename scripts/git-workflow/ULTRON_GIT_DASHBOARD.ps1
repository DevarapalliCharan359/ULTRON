<#
.SYNOPSIS
    Consolidated multi-agent dashboard displaying branch health, GitHub sync, conflicts, recent commits, and Python .venv status.
#>
param(
    [switch]$NoFetch
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
if (-not $NoFetch) {
    $null = Invoke-SafeFetchOrigin -RepoDir $paths.MainDir
}

$rows = @(
    (Get-WorkspaceGitState -Name "Main" -Path $paths.MainDir -ExpectedBranch "main"),
    (Get-WorkspaceGitState -Name "Antigravity" -Path $paths.AntigravityDir -ExpectedBranch "feature/llm-improvements"),
    (Get-WorkspaceGitState -Name "Codex" -Path $paths.CodexDir -ExpectedBranch "feature/voice-ui")
)

if (-not [Console]::IsOutputRedirected) { try { Clear-Host } catch {} }
Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host "                   ULTRON MULTI-AGENT WORKSPACE DASHBOARD" -ForegroundColor Cyan
Write-Host "  Repository : $($paths.ExpectedRemote)" -ForegroundColor Gray
Write-Host "  Root       : $($paths.BaseDir)" -ForegroundColor Gray
Write-Host "================================================================================" -ForegroundColor Cyan

$rows | Select-Object `
    @{ N = "Workspace"; E = { $_.Name } },
    @{ N = "Branch"; E = { $_.Branch } },
    @{ N = "Commit"; E = { $_.HeadSha } },
    @{ N = "AheadMain"; E = { $_.AheadMain } },
    @{ N = "BehindMain"; E = { $_.BehindMain } },
    @{ N = "Dirty"; E = { $_.DirtyCount } },
    @{ N = "Conflicts"; E = { $_.Conflicts.Count } },
    @{ N = "Venv"; E = { if ($_.VenvOk) { "OK" } else { "MISSING" } } } | Format-Table -AutoSize

Write-Host "Recent Commits Across Branches:" -ForegroundColor White
$branchesRes = Invoke-GitCapture -RepoDir $paths.MainDir -Args @("log", "--branches", "--remotes=origin", "--oneline", "--decorate", "-n", "10")
$branchesRes.Lines | ForEach-Object { Write-Host "  $_" -ForegroundColor Gray }

Write-Host "`nQuick Commands:" -ForegroundColor White
Write-Host "  .\SYNC_MAIN.ps1                | Update testing baseline from GitHub"
Write-Host "  .\SYNC_ANTIGRAVITY.ps1         | Sync Antigravity workspace cleanly"
Write-Host "  .\SYNC_CODEX.ps1               | Sync Codex workspace cleanly"
Write-Host "  .\BACKUP_ULTRON.ps1            | Snapshot all work & .env/.db before risky work"
Write-Host "  .\OPEN_ANTIGRAVITY_WORKSPACE.ps1 / .\OPEN_CODEX_WORKSPACE.ps1"
