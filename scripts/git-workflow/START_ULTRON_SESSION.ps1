<#
.SYNOPSIS
    Explicitly starts (or attaches to) an isolated ULTRON development session for Antigravity or Codex.
.DESCRIPTION
    Creates or attaches to a per-workspace session marker under %USERPROFILE%\.ultron\sessions\ (outside Git).
    While a session is 'active', scheduled automation (AUTO_SYNC_ULTRON.ps1) and Sync-FeatureWorkspace
    will NEVER modify, commit, or push that workspace.
    Timeout or process exit never completes a session — use END_ULTRON_SESSION.ps1 explicitly.
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("Antigravity", "Codex")]
    [string]$Workspace,
    [string]$StartedBy = "manual",
    [switch]$AttachExisting,
    [string]$SessionId = "",
    [string]$SessionsDir = "",
    [string]$WorkspacePath = "",
    [string]$ExpectedRemote = "",
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$spec = Resolve-UltronWorkspaceSpec -Workspace $Workspace -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
if ($DryRun) {
    $gitState = Get-WorkspaceGitState -Name $spec.Label -Path $spec.Path -ExpectedBranch $spec.Branch -ExpectedRemote $spec.ExpectedRemote
    if (-not $gitState.IsGitRepo -or -not $gitState.TopLevelValid -or -not $gitState.RemoteValid -or -not $gitState.BranchValid) {
        throw "[$($spec.Label)] DryRun validation failed (IsGitRepo=$($gitState.IsGitRepo), TopLevelValid=$($gitState.TopLevelValid), RemoteValid=$($gitState.RemoteValid), Branch=$($gitState.Branch))."
    }
    if (-not $AttachExisting -and ($gitState.HasIndexLock -or $gitState.HasActiveOp)) {
        throw "[$($spec.Label)] DryRun validation failed (HasIndexLock=$($gitState.HasIndexLock), HasActiveOp=$($gitState.HasActiveOp))."
    }
    $cur = Get-UltronSessionState -Workspace $Workspace -SessionsDir $SessionsDir
    Write-Host "[DryRun] [$($spec.Label)] Read-only check passed. Would start/attach session (current state=$($cur.State), branch=$($gitState.Branch), attach=$AttachExisting). No marker written." -ForegroundColor DarkGray
    exit 0
}

$res = Start-UltronSession -Workspace $Workspace -StartedBy $StartedBy -AttachExisting:$AttachExisting -SessionId $SessionId -SessionsDir $SessionsDir -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
Write-Host "[$($spec.Label)] Session $($res.Action): $($res.SessionId) (windows=$($res.Session.window_count))" -ForegroundColor Green
Write-Host "  Branch  : $($spec.Branch)"
Write-Host "  Marker  : $($res.FilePath)"
Write-Host "  AutoSync: BLOCKED until END_ULTRON_SESSION.ps1 -Workspace $Workspace is run." -ForegroundColor Yellow
