<#
.SYNOPSIS
    Safely validates, pre-session syncs, checks app availability, starts/attaches a session, and launches OpenAI Codex (or VS Code with -VSCode).
.DESCRIPTION
    Enforces strict read-only -DryRun (zero fetch/merge/session/clipboard/launch side effects).
    Checks app availability before creating a session, protects active sessions from branch mutations,
    and safely recovers ONLY a session created by this launch attempt if launching the app throws.
#>
param(
    [switch]$SkipSync,
    [switch]$VSCode,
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

$spec = Resolve-UltronWorkspaceSpec -Workspace "Codex" -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
$ws = $spec.Path

# 1. Validate workspace directory
if (-not (Test-Path -LiteralPath $ws -PathType Container)) {
    throw "[Codex] Launch aborted: workspace directory not found at '$ws'."
}

# 2. Validate local Git state (read-only)
$preState = Get-WorkspaceGitState -Name "Codex" -Path $ws -ExpectedBranch $spec.Branch -ExpectedRemote $spec.ExpectedRemote
if (-not $preState.IsGitRepo -or -not $preState.TopLevelValid -or -not $preState.RemoteValid -or -not $preState.BranchValid) {
    throw "[Codex] Launch aborted: invalid repository/remote/branch (IsGitRepo=$($preState.IsGitRepo), TopLevelValid=$($preState.TopLevelValid), RemoteValid=$($preState.RemoteValid), Branch=$($preState.Branch))."
}
if ($preState.HasIndexLock) {
    throw "[Codex] Launch aborted: Git index.lock is active at '$($preState.GitDir)\index.lock'."
}
if ($preState.HasActiveOp) {
    throw "[Codex] Launch aborted: active merge/rebase/cherry-pick/revert/bisect/conflict detected."
}

# 3. Validate existing session compatibility BEFORE mutating anything
$curSess = Get-UltronSessionState -Workspace "Codex" -SessionsDir $SessionsDir
if ($curSess.Exists -and -not $curSess.Valid) {
    throw "[Codex] Launch aborted: session marker invalid/corrupt ($($curSess.Error)). Recover manually with END_ULTRON_SESSION.ps1 -Workspace Codex -RecoverAbandoned -Reason '...'."
}
if ($curSess.Exists -and $curSess.State -eq "active" -and -not $AttachExisting) {
    throw "[Codex] Launch aborted: active session already exists (ID=$($curSess.Session.session_id)). Pass -AttachExisting to attach another window, or end/recover the session first."
}
if ($AttachExisting -and -not [string]::IsNullOrWhiteSpace($SessionId)) {
    if (-not $curSess.Exists -or $curSess.State -ne "active" -or [string]$curSess.Session.session_id -ne $SessionId) {
        throw "[Codex] Launch aborted: requested SessionId '$SessionId' does not match active session."
    }
}

# 4. Check target application availability BEFORE creating a session
$targetFound = $false
$targetDesc = ""
$codeCmd = $null
$appId = ""
if ($VSCode) {
    $codeCmd = Get-Command code.cmd, Code.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($codeCmd) { $targetFound = $true; $targetDesc = $codeCmd.Source }
} else {
    $pkg = Get-AppxPackage -Name "OpenAI.Codex" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $pkg) {
        $pkg = Get-AppxPackage -Name "OpenAI.Codex*" -ErrorAction SilentlyContinue | Where-Object { $_.Name -notlike "*PrimaryRuntime*" } | Select-Object -First 1
    }
    if ($pkg) {
        $appId = "shell:AppsFolder\$($pkg.PackageFamilyName)!App"
        $targetFound = $true
        $targetDesc = $appId
    }
}

# 5. Detect running process / open workspace
$normWs = Get-NormalizedFullPath -Path $ws
$procName = if ($VSCode) { "Code" } else { "Codex" }
$running = @(Get-Process -Name $procName -ErrorAction SilentlyContinue)
$wsAlreadyOpen = $false
if ($VSCode -and $running.Count -gt 0) {
    try {
        $cimMatches = @(Get-CimInstance Win32_Process -Filter "Name = 'Code.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and (($_.CommandLine -replace "/", "\") -like "*$normWs*") })
        $wsAlreadyOpen = ($cimMatches.Count -gt 0)
    } catch {}
}

# 6. Strict read-only DryRun — zero fetch, zero merge, zero session writes, zero clipboard, zero launch
if ($DryRun) {
    if ($SkipSync) {
        Write-Warning "[Codex] -SkipSync specified: pre-session fetch/sync would be bypassed."
    } elseif ($curSess.Exists -and $curSess.State -eq "active") {
        Write-Host "[DryRun] [Codex] Active session detected (attach mode) — pre-session sync would be skipped to protect active branch." -ForegroundColor DarkGray
    } elseif ($preState.DirtyCount -gt 0) {
        throw "[Codex] DryRun failed: workspace has $($preState.DirtyCount) uncommitted item(s); pre-session sync would abort launch (pass -SkipSync to bypass)."
    }
    Write-Host "[DryRun] [Codex] Read-only check passed at $($preState.Branch) @ $($preState.HeadSha) (session=$($curSess.State), attach=$AttachExisting, targetFound=$targetFound, running=$($running.Count -gt 0), workspaceOpen=$wsAlreadyOpen). No Git, session, clipboard, or process changes made." -ForegroundColor DarkGray
    exit 0
}

if (-not $targetFound) {
    if ($VSCode) {
        throw "[Codex] Launch aborted: VS Code executable not found in PATH."
    }
    throw "[Codex] Launch aborted: OpenAI.Codex Store app was not detected. Re-run with -VSCode to open $ws in VS Code."
}

# 7. Safe pre-session sync (only when NOT attaching to an active session and NOT -SkipSync)
if ($SkipSync) {
    Write-Warning "[Codex] -SkipSync specified: bypassing remote fetch/sync by manual override. Verify local Git state carefully."
} elseif ($curSess.Exists -and $curSess.State -eq "active") {
    Write-Host "[Codex] Attaching to active session ($($curSess.Session.session_id)) — skipping sync so active branch/worktree is untouched." -ForegroundColor Cyan
} else {
    Sync-FeatureWorkspace -AgentLabel "Codex" -WorkspaceKey "Codex" -WorkspacePath $ws -ExpectedBranch $spec.Branch -SessionsDir $SessionsDir -LocksDir $LocksDir -ExpectedRemote $spec.ExpectedRemote | Out-Null
}

# 8. Create or attach to session
$sess = Start-UltronSession -Workspace "Codex" -StartedBy "OPEN_CODEX_WORKSPACE.ps1" -AttachExisting:$AttachExisting -SessionId $SessionId -SessionsDir $SessionsDir -WorkspacePath $ws -ExpectedRemote $spec.ExpectedRemote
$createdNewSession = ($sess.Action -eq "started")
Write-Host "[Codex] Session $($sess.Action): $($sess.SessionId) (windows=$($sess.Session.window_count))." -ForegroundColor Green

try {
    Set-Clipboard -Value $ws
    Write-Host "[Codex] Copied workspace path to clipboard: $ws" -ForegroundColor DarkGray
} catch {
    Write-Warning "[Codex] Could not copy workspace path to clipboard: $($_.Exception.Message)"
}

# 9. Avoid duplicate windows unless -ForceNewWindow is supplied
if (($wsAlreadyOpen -or $running.Count -gt 0) -and -not $ForceNewWindow) {
    $note = if ($wsAlreadyOpen) { "workspace is already open" } else { "$procName is already running (PID(s): $(($running.Id) -join ', '))" }
    Write-Host "[Codex] $note. Not spawning a duplicate window (pass -ForceNewWindow to force)." -ForegroundColor Yellow
    exit 0
}

# 10. Launch application; if launch throws and THIS attempt created a fresh session, recover ONLY that new session
try {
    if ($VSCode) {
        Write-Host "[Codex] Launching VS Code in workspace: $ws" -ForegroundColor Cyan
        Start-Process -FilePath $codeCmd.Source -ArgumentList "`"$ws`"" -WorkingDirectory $ws -ErrorAction Stop
    } else {
        Write-Host "[Codex] Launching OpenAI Codex Desktop App ($targetDesc)..." -ForegroundColor Cyan
        Write-Host "[Codex] Select workspace folder in Codex: $ws" -ForegroundColor Yellow
        Start-Process -FilePath "explorer.exe" -ArgumentList $appId -ErrorAction Stop
    }
} catch {
    $launchErr = $_.Exception.Message
    if ($createdNewSession) {
        try {
            $null = Recover-UltronSession -Workspace "Codex" -Reason "Launcher failed to start $procName`: $launchErr" -RecoveredBy "OPEN_CODEX_WORKSPACE.ps1" -SessionsDir $SessionsDir -WorkspacePath $ws -ExpectedRemote $spec.ExpectedRemote
            Write-Warning "[Codex] Launch failed; newly created session '$($sess.SessionId)' was safely marked 'recovered' (ready_for_auto_commit=false)."
        } catch {
            Write-Warning "[Codex] Launch failed and rollback recovery also errored: $($_.Exception.Message)"
        }
    }
    throw "[Codex] Launch failed: $launchErr"
}
