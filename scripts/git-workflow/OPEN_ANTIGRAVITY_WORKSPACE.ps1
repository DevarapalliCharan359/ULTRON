<#
.SYNOPSIS
    Safely validates, pre-session syncs, checks app availability, starts/attaches a session, and launches Antigravity IDE.
.DESCRIPTION
    Enforces strict read-only -DryRun (zero fetch/merge/session/launch side effects).
    Checks executable availability before creating a session, protects active sessions from branch mutations,
    and safely recovers ONLY a session created by this launch attempt if launching the app throws.
#>
param(
    [switch]$SkipSync,
    [switch]$AttachExisting,
    [string]$SessionId = "",
    [switch]$ForceNewWindow,
    [string]$SessionsDir = "",
    [string]$LocksDir = "",
    [string]$WorkspacePath = "",
    [string]$ExpectedRemote = "",
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$spec = Resolve-UltronWorkspaceSpec -Workspace "Antigravity" -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
$ws = $spec.Path

# 1. Validate workspace directory
if (-not (Test-Path -LiteralPath $ws -PathType Container)) {
    throw "[Antigravity] Launch aborted: workspace directory not found at '$ws'."
}

# 2. Validate local Git state (read-only)
$preState = Get-WorkspaceGitState -Name "Antigravity" -Path $ws -ExpectedBranch $spec.Branch -ExpectedRemote $spec.ExpectedRemote
if (-not $preState.IsGitRepo -or -not $preState.TopLevelValid -or -not $preState.RemoteValid -or -not $preState.BranchValid) {
    throw "[Antigravity] Launch aborted: invalid repository/remote/branch (IsGitRepo=$($preState.IsGitRepo), TopLevelValid=$($preState.TopLevelValid), RemoteValid=$($preState.RemoteValid), Branch=$($preState.Branch))."
}
if ($preState.HasIndexLock) {
    throw "[Antigravity] Launch aborted: Git index.lock is active at '$($preState.GitDir)\index.lock'."
}
if ($preState.HasActiveOp) {
    throw "[Antigravity] Launch aborted: active merge/rebase/cherry-pick/revert/bisect/conflict detected."
}

# 3. Validate existing session compatibility BEFORE mutating anything
$curSess = Get-UltronSessionState -Workspace "Antigravity" -SessionsDir $SessionsDir
if ($curSess.Exists -and -not $curSess.Valid) {
    throw "[Antigravity] Launch aborted: session marker invalid/corrupt ($($curSess.Error)). Recover manually with END_ULTRON_SESSION.ps1 -Workspace Antigravity -RecoverAbandoned -Reason '...'."
}
if ($curSess.Exists -and $curSess.State -eq "active" -and -not $AttachExisting) {
    throw "[Antigravity] Launch aborted: active session already exists (ID=$($curSess.Session.session_id)). Pass -AttachExisting to attach another window, or end/recover the session first."
}
if ($AttachExisting -and -not [string]::IsNullOrWhiteSpace($SessionId)) {
    if (-not $curSess.Exists -or $curSess.State -ne "active" -or [string]$curSess.Session.session_id -ne $SessionId) {
        throw "[Antigravity] Launch aborted: requested SessionId '$SessionId' does not match active session."
    }
}

# 4. Check executable availability BEFORE creating a session (prevents orphaned active sessions)
$exe = @(
    "$env:LOCALAPPDATA\Programs\antigravity\Antigravity.exe"
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $exe) {
    $cmd = Get-Command Antigravity.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { $exe = $cmd.Source }
}

# 5. Detect whether this exact workspace or IDE is already open
$normWs = Get-NormalizedFullPath -Path $ws
$allIdeProcs = @(Get-Process -Name "Antigravity" -ErrorAction SilentlyContinue)
$wsAlreadyOpen = $false
if ($allIdeProcs.Count -gt 0) {
    try {
        $cimMatches = @(Get-CimInstance Win32_Process -Filter "Name = 'Antigravity.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and (($_.CommandLine -replace "/", "\") -like "*$normWs*") })
        $wsAlreadyOpen = ($cimMatches.Count -gt 0)
    } catch {}
}

# 6. Strict read-only DryRun — zero fetch, zero merge, zero session writes, zero launch
if ($DryRun) {
    if ($SkipSync) {
        Write-Warning "[Antigravity] -SkipSync specified: pre-session fetch/sync would be bypassed."
    } elseif ($curSess.Exists -and $curSess.State -eq "active") {
        Write-Host "[DryRun] [Antigravity] Active session detected (attach mode) — pre-session sync would be skipped to protect active branch." -ForegroundColor DarkGray
    } elseif ($preState.DirtyCount -gt 0) {
        throw "[Antigravity] DryRun failed: workspace has $($preState.DirtyCount) uncommitted item(s); pre-session sync would abort launch (pass -SkipSync to bypass)."
    }
    Write-Host "[DryRun] [Antigravity] Read-only check passed at $($preState.Branch) @ $($preState.HeadSha) (session=$($curSess.State), attach=$AttachExisting, exeFound=$([bool]$exe), ideRunning=$($allIdeProcs.Count -gt 0), workspaceOpen=$wsAlreadyOpen). No Git, session, or process changes made." -ForegroundColor DarkGray
    exit 0
}

if (-not $exe) {
    throw "[Antigravity] Launch aborted: Antigravity.exe not found at $env:LOCALAPPDATA\Programs\antigravity\Antigravity.exe."
}

# 7. Safe pre-session sync (only when NOT attaching to an active session and NOT -SkipSync)
if ($SkipSync) {
    Write-Warning "[Antigravity] -SkipSync specified: bypassing remote fetch/sync by manual override. Verify local Git state carefully."
} elseif ($curSess.Exists -and $curSess.State -eq "active") {
    Write-Host "[Antigravity] Attaching to active session ($($curSess.Session.session_id)) — skipping sync so active branch/worktree is untouched." -ForegroundColor Cyan
} else {
    Sync-FeatureWorkspace -AgentLabel "Antigravity" -WorkspaceKey "Antigravity" -WorkspacePath $ws -ExpectedBranch $spec.Branch -SessionsDir $SessionsDir -LocksDir $LocksDir -ExpectedRemote $spec.ExpectedRemote | Out-Null
}

# 8. Create or attach to session
$sess = Start-UltronSession -Workspace "Antigravity" -StartedBy "OPEN_ANTIGRAVITY_WORKSPACE.ps1" -AttachExisting:$AttachExisting -SessionId $SessionId -SessionsDir $SessionsDir -WorkspacePath $ws -ExpectedRemote $spec.ExpectedRemote
$createdNewSession = ($sess.Action -eq "started")
Write-Host "[Antigravity] Session $($sess.Action): $($sess.SessionId) (windows=$($sess.Session.window_count))." -ForegroundColor Green

# 9. Avoid spawning duplicate windows when already open unless -ForceNewWindow is supplied
if (($wsAlreadyOpen -or $allIdeProcs.Count -gt 0) -and -not $ForceNewWindow) {
    $note = if ($wsAlreadyOpen) { "workspace is already open" } else { "Antigravity IDE is already running (PID(s): $(($allIdeProcs.Id) -join ', '))" }
    Write-Host "[Antigravity] $note. Not spawning a duplicate window (pass -ForceNewWindow to force)." -ForegroundColor Yellow
    exit 0
}

# 10. Launch IDE; if launch throws and THIS attempt created a fresh session, recover ONLY that new session
try {
    Write-Host "[Antigravity] Launching Antigravity IDE in: $ws" -ForegroundColor Cyan
    Start-Process -FilePath $exe -ArgumentList "`"$ws`"" -WorkingDirectory $ws -ErrorAction Stop
} catch {
    $launchErr = $_.Exception.Message
    if ($createdNewSession) {
        try {
            $null = Recover-UltronSession -Workspace "Antigravity" -Reason "Launcher failed to start Antigravity IDE: $launchErr" -RecoveredBy "OPEN_ANTIGRAVITY_WORKSPACE.ps1" -SessionsDir $SessionsDir -WorkspacePath $ws -ExpectedRemote $spec.ExpectedRemote
            Write-Warning "[Antigravity] Launch failed; newly created session '$($sess.SessionId)' was safely marked 'recovered' (ready_for_auto_commit=false)."
        } catch {
            Write-Warning "[Antigravity] Launch failed and rollback recovery also errored: $($_.Exception.Message)"
        }
    }
    throw "[Antigravity] Launch failed: $launchErr"
}
