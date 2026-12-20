<#
.SYNOPSIS
    Safely fast-forwards the primary ULTRON 'main' testing workspace with approved GitHub changes on origin/main.
#>
param(
    [switch]$AllowUntrackedWorkflowFiles
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
$state = Get-WorkspaceGitState -Name "Main" -Path $paths.MainDir -ExpectedBranch "main"
if (-not $state.IsGitRepo) { throw "Main repo not found at $($paths.MainDir): $($state.Error)" }
if (-not $state.RemoteValid) { throw "Main remote mismatch: $($state.RemoteUrl)" }
if (-not $state.BranchValid) { throw "Main workspace is on '$($state.Branch)' instead of 'main'." }
if ($state.InMerge -or $state.InRebase -or $state.InCherryPick -or $state.Conflicts.Count -gt 0) {
    throw "Active merge/rebase/conflict in Main workspace. Resolve manually before syncing."
}

# Check for tracked/staged changes (and optionally untracked files)
$trackedDirty = @($state.DirtyFiles | Where-Object { $_ -notmatch "^\?\?\s+" })
$untrackedDirty = @($state.DirtyFiles | Where-Object { $_ -match "^\?\?\s+" })
if ($trackedDirty.Count -gt 0) {
    $trackedDirty | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
    throw "Main workspace has tracked/staged uncommitted modifications. Preserving local work — sync aborted."
}
if ($untrackedDirty.Count -gt 0 -and -not $AllowUntrackedWorkflowFiles) {
    $nonWorkflow = @($untrackedDirty | Where-Object { $_ -notmatch "scripts/git-workflow/|ULTRON_AGENT_WORKFLOW\.md" })
    if ($nonWorkflow.Count -gt 0) {
        $nonWorkflow | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
        throw "Main workspace has untracked files outside scripts/git-workflow/. Preserve or inspect before syncing."
    }
    Write-Host "[Main] Note: Local workflow docs/scripts are untracked in main/ and will be preserved cleanly." -ForegroundColor DarkGray
}

Write-Host "[Main] Fetching latest approved commits from origin..." -ForegroundColor Cyan
$fetch = Invoke-SafeFetchOrigin -RepoDir $paths.MainDir
if ($fetch.ExitCode -ne 0) { throw "git fetch origin failed: $($fetch.Output)" }

$afterFetch = Get-WorkspaceGitState -Name "Main" -Path $paths.MainDir -ExpectedBranch "main"
if ($afterFetch.UnpushedCommits -gt 0) {
    throw "[Main] Local main has $($afterFetch.UnpushedCommits) unpushed commit(s). Refusing automatic overwrite."
}
if ($afterFetch.BehindRemote -eq 0) {
    Write-Host "[Main] Already synchronized with origin/main @ $($afterFetch.OriginMainSha)." -ForegroundColor Green
    exit 0
}

Write-Host "[Main] Fast-forwarding main by $($afterFetch.BehindRemote) commit(s) to origin/main ($($afterFetch.OriginMainSha))..." -ForegroundColor Cyan
$pull = Invoke-GitCapture -RepoDir $paths.MainDir -Args @("merge", "--ff-only", "origin/main")
if ($pull.ExitCode -ne 0) {
    throw "[Main] Fast-forward failed cleanly without discarding changes: $($pull.Output)"
}

$final = Get-WorkspaceGitState -Name "Main" -Path $paths.MainDir -ExpectedBranch "main"
Write-Host "[Main] Synchronized successfully: $($final.Branch) @ $($final.HeadSha) - $($final.HeadSubject)" -ForegroundColor Green
