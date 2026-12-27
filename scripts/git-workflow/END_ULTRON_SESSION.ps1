<#
.SYNOPSIS
    Explicitly completes (or manually recovers) an isolated ULTRON development session for Antigravity or Codex.
.DESCRIPTION
    Normal completion records HEAD and a full NUL-delimited working-tree + index SHA-256 snapshot digest
    so AUTO_SYNC_ULTRON.ps1 may validate, commit, and push ONLY the exact explicitly completed snapshot.
    Manual abandoned-session recovery (-RecoverAbandoned -Reason "...") archives the old marker to a unique
    non-overwriting filename and sets state='recovered' with ready_for_auto_commit=false — uncommitted changes
    are NEVER deleted or auto-committed.
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("Antigravity", "Codex")]
    [string]$Workspace,
    [string]$SessionId = "",
    [string]$CompletedBy = "manual",
    [string]$Note = "",
    [switch]$NoAutoCommit,
    [switch]$RecoverAbandoned,
    [string]$Reason = "",
    [string]$SessionsDir = "",
    [string]$WorkspacePath = "",
    [string]$ExpectedRemote = "",
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$spec = Resolve-UltronWorkspaceSpec -Workspace $Workspace -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote

if ($RecoverAbandoned) {
    if ([string]::IsNullOrWhiteSpace($Reason)) {
        throw "[$($spec.Label)] -RecoverAbandoned requires a non-empty -Reason describing why the session is being recovered."
    }
    if ($DryRun) {
        $cur = Get-UltronSessionState -Workspace $Workspace -SessionsDir $SessionsDir
        Write-Host "[DryRun] [$($spec.Label)] Would archive and recover session (state=$($cur.State), reason='$Reason'). Uncommitted files stay untouched and NOT ready for auto-commit. No marker written." -ForegroundColor DarkGray
        exit 0
    }
    $rec = Recover-UltronSession -Workspace $Workspace -Reason $Reason -RecoveredBy $CompletedBy -SessionsDir $SessionsDir -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
    Write-Host "[$($spec.Label)] Abandoned session recovered safely (ID=$($rec.SessionId))." -ForegroundColor Yellow
    Write-Host "  Archived : $($rec.ArchivePath)"
    Write-Host "  Marker   : $($rec.FilePath)"
    Write-Host "  AutoSync : BLOCKED (ready_for_auto_commit=false). Review git status manually before committing." -ForegroundColor Yellow
    exit 0
}

if ($DryRun) {
    $cur = Get-UltronSessionState -Workspace $Workspace -SessionsDir $SessionsDir
    $gitState = Get-WorkspaceGitState -Name $spec.Label -Path $spec.Path -ExpectedBranch $spec.Branch -ExpectedRemote $spec.ExpectedRemote
    Write-Host "[DryRun] [$($spec.Label)] Would complete session (state=$($cur.State), id=$(if ($cur.Session) { $cur.Session.session_id } else { 'none' }), branch=$($gitState.Branch), ready_for_auto_commit=$(-not $NoAutoCommit)). No marker written." -ForegroundColor DarkGray
    exit 0
}

$done = End-UltronSession -Workspace $Workspace -SessionId $SessionId -CompletedBy $CompletedBy -Note $Note -NoAutoCommit:$NoAutoCommit -SessionsDir $SessionsDir -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
Write-Host "[$($spec.Label)] Session completed: $($done.SessionId)" -ForegroundColor Green
Write-Host "  Branch             : $($spec.Branch)"
Write-Host "  HEAD snapshot      : $($done.Session.completed_head_sha)"
Write-Host "  Eligible files     : $($done.Session.completed_eligible_paths.Count)"
Write-Host "  ReadyForAutoCommit : $($done.Session.ready_for_auto_commit)"
Write-Host "  Marker             : $($done.FilePath)"
if ($done.Session.ready_for_auto_commit) {
    Write-Host "  Note               : Do not edit further without starting a new session; AUTO_SYNC_ULTRON.ps1 will abort if the snapshot changes after completion." -ForegroundColor Cyan
}
