<#
.SYNOPSIS
    Checks GitHub synchronization, local status, uncommitted changes, unpushed commits, and conflicts across all 3 ULTRON workspaces.
#>
param(
    [switch]$NoFetch
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
if (-not (Test-Path -LiteralPath $paths.MainDir)) {
    throw "Main workspace not found at: $($paths.MainDir)"
}

if (-not $NoFetch) {
    Write-Host "Fetching latest remote refs from GitHub (origin)..." -ForegroundColor Cyan
    $fetch = Invoke-SafeFetchOrigin -RepoDir $paths.MainDir
    if ($fetch.ExitCode -ne 0) {
        Write-Warning "Could not reach GitHub during fetch (showing cached remote state): $($fetch.Output)"
    }
}

$targets = @(
    @{ Name = "Main (Testing)"; Path = $paths.MainDir; Branch = "main" },
    @{ Name = "Antigravity"; Path = $paths.AntigravityDir; Branch = "feature/llm-improvements" },
    @{ Name = "Codex"; Path = $paths.CodexDir; Branch = "feature/voice-ui" }
)

Write-Host "`n================ ULTRON GIT STATUS REPORT ================" -ForegroundColor Cyan
foreach ($t in $targets) {
    $st = Get-WorkspaceGitState -Name $t.Name -Path $t.Path -ExpectedBranch $t.Branch
    Write-Host "`n[$($st.Name)]" -ForegroundColor White
    Write-Host "  Path           : $($st.Path)"
    if (-not $st.IsGitRepo) {
        Write-Host "  Status         : ERROR - $($st.Error)" -ForegroundColor Red
        continue
    }
    $remoteTag = if ($st.RemoteValid) { "OK ($($st.RemoteUrl))" } else { "MISMATCH ($($st.RemoteUrl))" }
    $branchTag = if ($st.BranchValid) { "$($st.Branch) [OK]" } else { "$($st.Branch) [EXPECTED: $($st.ExpectedBranch)]" }
    Write-Host "  Remote         : $remoteTag" -ForegroundColor $(if ($st.RemoteValid) { "Green" } else { "Red" })
    Write-Host "  Branch         : $branchTag @ $($st.HeadSha) - $($st.HeadSubject)" -ForegroundColor $(if ($st.BranchValid) { "Green" } else { "Yellow" })
    Write-Host "  origin/main    : $($st.OriginMainSha) (Ahead: $($st.AheadMain), Behind: $($st.BehindMain))"
    Write-Host "  origin/branch  : $(if ($st.HasRemoteBranch) { "Present (Unpushed: $($st.UnpushedCommits), Behind: $($st.BehindRemote))" } else { "Not pushed to origin yet (Local ahead of main: $($st.AheadMain))" })"
    Write-Host "  Working Tree   : $(if ($st.DirtyCount -eq 0) { 'Clean' } else { "$($st.DirtyCount) uncommitted item(s)" })" -ForegroundColor $(if ($st.DirtyCount -eq 0) { "Green" } else { "Yellow" })
    if ($st.DirtyCount -gt 0) {
        $st.DirtyFiles | Select-Object -First 15 | ForEach-Object { Write-Host "    $_" -ForegroundColor Yellow }
        if ($st.DirtyCount -gt 15) { Write-Host "    ... ($($st.DirtyCount - 15) more)" -ForegroundColor Yellow }
    }
    if ($st.Conflicts.Count -gt 0 -or $st.InMerge -or $st.InRebase -or $st.InCherryPick) {
        Write-Host "  ALERT          : Merge=$($st.InMerge) Rebase=$($st.InRebase) CherryPick=$($st.InCherryPick) Conflicts=$($st.Conflicts.Count)" -ForegroundColor Red
        $st.Conflicts | ForEach-Object { Write-Host "    CONFLICT: $_" -ForegroundColor Red }
    } else {
        Write-Host "  Conflicts      : None" -ForegroundColor Green
    }
    Write-Host "  Python .venv   : $(if ($st.VenvOk) { $st.VenvInfo } else { 'Missing .venv' })" -ForegroundColor $(if ($st.VenvOk) { "Green" } else { "Red" })
}
Write-Host "`n===========================================================" -ForegroundColor Cyan
