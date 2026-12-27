<#
.SYNOPSIS
    Automated 3-hour Git & GitHub synchronization for ULTRON workspaces (Antigravity, Codex, Main).
.DESCRIPTION
    Enforces persistent exclusive locking (shared with launchers and SYNC_* scripts), strict read-only -DryRun,
    separate -FetchOnly mode, NUL-delimited working-tree + index snapshot authorization, strict staged blob
    verification, compare-and-update session transitions, isolated timed test runs, secret scanning, and
    remote SHA verification after ordinary pushes.
    NEVER force-pushes, NEVER auto-commits Main, and NEVER commits based solely on inactivity.
#>
param(
    [int]$SettleSeconds = 120,
    [int]$TestTimeoutSeconds = 300,
    [int]$MaxLogBytes = 2097152,
    [string]$LogPath = (Join-Path $env:USERPROFILE ".ultron\logs\git_sync.log"),
    [string]$SessionsDir = "",
    [string]$LocksDir = "",
    [string]$MainDir = "",
    [string]$AntigravityDir = "",
    [string]$CodexDir = "",
    [string]$ExpectedRemote = "",
    [switch]$FullTests,
    [switch]$FetchOnly,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$logDir = Split-Path -Parent $LogPath
if (-not (Test-Path -LiteralPath $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

function Write-SyncLog {
    param(
        [string]$Level,
        [string]$Message
    )
    $safeMsg = Protect-UltronLogText -Text $Message
    if (Test-Path -LiteralPath $LogPath -PathType Leaf) {
        try {
            if ((Get-Item -LiteralPath $LogPath).Length -ge $MaxLogBytes) {
                $rot = "$LogPath.1"
                if (Test-Path -LiteralPath $rot) { Remove-Item -LiteralPath $rot -Force -ErrorAction SilentlyContinue }
                Move-Item -LiteralPath $LogPath -Destination $rot -Force
            }
        } catch {}
    }
    $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Level, $safeMsg
    Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
    if (-not [Console]::IsOutputRedirected -or $env:ULTRON_SYNC_ECHO -eq "1") {
        Write-Host $line
    }
}

function Find-SecretInFiles {
    param(
        [string]$WorkspacePath,
        [string[]]$RelPaths
    )
    $rules = Get-UltronSecretPatterns
    $hits = @()
    foreach ($rel in $RelPaths) {
        if ($rel -match "\.(?:png|jpg|jpeg|gif|ico|webp|mp3|wav|exe|lnk|bundle|jsonl)$") { continue }
        $full = Join-Path $WorkspacePath ($rel -replace "/", "\")
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { continue }
        try {
            $raw = [System.IO.File]::ReadAllText($full)
            foreach ($rule in $rules) {
                if ($raw -match $rule.Pattern) {
                    # Never include matched credential text — log file path and rule label only.
                    $hits += "$rel [rule=$($rule.Label)]"
                    break
                }
            }
        } catch {}
    }
    return $hits
}

function Get-MeaningfulCommitMessage {
    param(
        [string]$AgentName,
        [string[]]$RelPaths
    )
    $joined = ($RelPaths -join "`n").ToLower()
    if ($AgentName -eq "Codex" -or $joined -match "ultron/ui/|ultron/core/voice\.py|codex_") {
        if ($joined -match "codex_") {
            return "Automated sync: Codex frontend integration"
        }
        return "Automated sync: UI and animation updates"
    }
    if ($joined -match "scripts/git-workflow/") {
        return "Automated sync: Git automation updates"
    }
    if ($joined -match "ultron/core/(?:brain|cognition|llm_providers|telemetry|memory|butler|subconscious|rag|quality|orchestrator)\.py") {
        return "Automated sync: AI performance improvements"
    }
    return "Automated sync: ULTRON maintenance"
}

function Invoke-IsolatedProcess {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [Parameter(Mandatory = $true)][int]$TimeoutSeconds,
        [Parameter(Mandatory = $true)][string]$IsolatedHomeDir
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $psi.Arguments = ConvertTo-WindowsArgString -Arguments $Arguments
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $psi.StandardErrorEncoding = [System.Text.UTF8Encoding]::new($false)

    # Isolate Python home/config/DBs and PowerShell module cache from live ~/.ultron and repo cwd
    $isoAppData = Join-Path $IsolatedHomeDir "AppData\Roaming"
    $isoLocalAppData = Join-Path $IsolatedHomeDir "AppData\Local"
    New-Item -ItemType Directory -Path $isoAppData, (Join-Path $isoLocalAppData "Microsoft\Windows\PowerShell") -Force | Out-Null
    $psi.EnvironmentVariables["QT_QPA_PLATFORM"] = "offscreen"
    $psi.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1"
    $psi.EnvironmentVariables["PYTHONPYCACHEPREFIX"] = (Join-Path $IsolatedHomeDir "pycache")
    $psi.EnvironmentVariables["USERPROFILE"] = $IsolatedHomeDir
    $psi.EnvironmentVariables["HOME"] = $IsolatedHomeDir
    $psi.EnvironmentVariables["APPDATA"] = $isoAppData
    $psi.EnvironmentVariables["LOCALAPPDATA"] = $isoLocalAppData
    foreach ($secretEnv in @("GROQ_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_CALENDAR_TOKEN", "HF_TOKEN")) {
        if ($psi.EnvironmentVariables.ContainsKey($secretEnv)) {
            $psi.EnvironmentVariables.Remove($secretEnv)
        }
    }

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    try {
        if (-not $proc.Start()) {
            $sw.Stop()
            return [pscustomobject]@{ ExitCode = -1; TimedOut = $false; DurationSec = [math]::Round($sw.Elapsed.TotalSeconds, 2); StdOut = ""; StdErr = "Failed to launch test process." }
        }
        $outTask = $proc.StandardOutput.ReadToEndAsync()
        $errTask = $proc.StandardError.ReadToEndAsync()
        $finished = $proc.WaitForExit([Math]::Max(1, $TimeoutSeconds) * 1000)
        if (-not $finished) {
            try {
                # Terminate full child process tree safely on Windows
                $null = & taskkill /T /F /PID $proc.Id 2>&1
            } catch {
                try { $proc.Kill() } catch {}
            }
            $sw.Stop()
            return [pscustomobject]@{ ExitCode = -1; TimedOut = $true; DurationSec = [math]::Round($sw.Elapsed.TotalSeconds, 2); StdOut = ""; StdErr = "Process exceeded timeout of ${TimeoutSeconds}s and was terminated." }
        }
        $proc.WaitForExit()
        $sw.Stop()
        return [pscustomobject]@{
            ExitCode    = $proc.ExitCode
            TimedOut    = $false
            DurationSec = [math]::Round($sw.Elapsed.TotalSeconds, 2)
            StdOut      = $outTask.GetAwaiter().GetResult()
            StdErr      = $errTask.GetAwaiter().GetResult()
        }
    } finally {
        if ($null -ne $proc) { $proc.Dispose() }
    }
}

function Invoke-WorkspaceTests {
    param(
        [string]$WorkspacePath,
        [string]$AgentName,
        [bool]$RunFull,
        [int]$TimeoutSeconds = 300
    )
    $py = Join-Path $WorkspacePath ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        return [pscustomobject]@{
            Workspace = $AgentName; Suite = "missing_venv"; Ok = $false; TimedOut = $false
            DurationSec = 0; Summary = "Missing .venv Python at $py"; Diagnostics = ""
        }
    }

    # Resolve & verify every required test file exists (missing suite MUST fail, never silently succeed)
    $requiredFiles = @()
    if ($RunFull) {
        $requiredFiles += (Join-Path $WorkspacePath "tests")
        $testArgs = @("-B", "-m", "unittest", "discover", "-s", "tests", "-q")
        $suiteDesc = "full unittest discover"
    } elseif ($AgentName -eq "Codex") {
        $requiredFiles += @(
            (Join-Path $WorkspacePath "tests\test_animation_system.py"),
            (Join-Path $WorkspacePath "tests\test_ultron.py")
        )
        $testArgs = @("-B", "-m", "unittest", "tests.test_animation_system", "tests.test_ultron.TestSafety", "tests.test_ultron.TestAudioAndVoice", "-q")
        $suiteDesc = "animation + safety + audio"
    } elseif ($AgentName -eq "Main") {
        $requiredFiles += @(
            (Join-Path $WorkspacePath "tests\test_animation_system.py"),
            (Join-Path $WorkspacePath "tests\test_ultron.py")
        )
        $suites = @(
            "tests.test_animation_system",
            "tests.test_ultron.TestSafety",
            "tests.test_ultron.TestPersistentMemorySystem",
            "tests.test_ultron.TestCognitiveSafetyAndDatasets"
        )
        if (Test-Path -LiteralPath (Join-Path $WorkspacePath "tests\test_ultron_evolution.py")) {
            $suites += "tests.test_ultron_evolution"
        }
        $testArgs = @("-B", "-m", "unittest") + $suites + @("-q")
        $suiteDesc = "main baseline"
    } else {
        $requiredFiles += @(
            (Join-Path $WorkspacePath "tests\test_animation_system.py"),
            (Join-Path $WorkspacePath "tests\test_ultron.py")
        )
        $suites = @(
            "tests.test_animation_system",
            "tests.test_ultron.TestSafety",
            "tests.test_ultron.TestLowLatencyHumanConversation",
            "tests.test_ultron.TestNextGenIntelligenceAndPerformance",
            "tests.test_ultron.TestPersistentMemorySystem",
            "tests.test_ultron.TestCognitiveSafetyAndDatasets"
        )
        if (Test-Path -LiteralPath (Join-Path $WorkspacePath "tests\test_ultron_evolution.py")) {
            $suites += "tests.test_ultron_evolution"
        }
        $testArgs = @("-B", "-m", "unittest") + $suites + @("-q")
        $suiteDesc = "core + safety + cognitive + next-gen + memory + animation + evolution"
    }

    foreach ($rf in $requiredFiles) {
        if (-not (Test-Path -LiteralPath $rf)) {
            return [pscustomobject]@{
                Workspace = $AgentName; Suite = $suiteDesc; Ok = $false; TimedOut = $false
                DurationSec = 0; Summary = "Required test path missing: $rf"; Diagnostics = ""
            }
        }
    }

    # Create isolated temp home directory so tests NEVER write to ~/.ultron DBs, config, or telemetry logs
    $isoHome = Join-Path ([System.IO.Path]::GetTempPath()) ("ultron_test_home_" + [guid]::NewGuid().ToString("N").Substring(0, 10))
    New-Item -ItemType Directory -Path (Join-Path $isoHome ".ultron\logs") -Force | Out-Null
    $totalSw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        # Redirect compileall bytecode outside the working tree via PYTHONPYCACHEPREFIX
        $compCode = "import compileall, sys; ok = compileall.compile_dir('ultron', quiet=2) and compileall.compile_dir('tests', quiet=2); sys.exit(0 if ok else 1)"
        $envPy = Join-Path $isoHome "pycache"
        New-Item -ItemType Directory -Path $envPy -Force | Out-Null
        $compRes = Invoke-IsolatedProcess -FilePath $py -Arguments @("-B", "-c", $compCode) -WorkingDirectory $WorkspacePath -TimeoutSeconds ([Math]::Min(120, $TimeoutSeconds)) -IsolatedHomeDir $isoHome
        if ($compRes.TimedOut -or $compRes.ExitCode -ne 0) {
            $totalSw.Stop()
            $diag = Protect-UltronLogText (($compRes.StdOut + "`n" + $compRes.StdErr).Trim())
            return [pscustomobject]@{
                Workspace = $AgentName; Suite = "$suiteDesc (compile)"; Ok = $false; TimedOut = $compRes.TimedOut
                DurationSec = [math]::Round($totalSw.Elapsed.TotalSeconds, 2)
                Summary = if ($compRes.TimedOut) { "compileall TIMED OUT (${TimeoutSeconds}s)" } else { "compileall failed" }
                Diagnostics = $diag
            }
        }
        $remainingSec = [Math]::Max(5, $TimeoutSeconds - [int][math]::Floor($totalSw.Elapsed.TotalSeconds))
        $uRes = Invoke-IsolatedProcess -FilePath $py -Arguments $testArgs -WorkingDirectory $WorkspacePath -TimeoutSeconds $remainingSec -IsolatedHomeDir $isoHome
        $totalSw.Stop()
        $tail = Protect-UltronLogText (((($uRes.StdOut + "`n" + $uRes.StdErr) -split "\r?\n") | Where-Object { $_.Trim() -ne "" } | Select-Object -Last 8) -join " | ")
        if ($uRes.TimedOut) {
            return [pscustomobject]@{
                Workspace = $AgentName; Suite = $suiteDesc; Ok = $false; TimedOut = $true
                DurationSec = [math]::Round($totalSw.Elapsed.TotalSeconds, 2)
                Summary = "TIMED OUT after $($totalSw.Elapsed.TotalSeconds.ToString('0.0'))s ($suiteDesc)"
                Diagnostics = $tail
            }
        }
        if ($uRes.ExitCode -ne 0) {
            return [pscustomobject]@{
                Workspace = $AgentName; Suite = $suiteDesc; Ok = $false; TimedOut = $false
                DurationSec = [math]::Round($totalSw.Elapsed.TotalSeconds, 2)
                Summary = "Tests FAILED in $($totalSw.Elapsed.TotalSeconds.ToString('0.0'))s ($suiteDesc)"
                Diagnostics = $tail
            }
        }
        return [pscustomobject]@{
            Workspace = $AgentName; Suite = $suiteDesc; Ok = $true; TimedOut = $false
            DurationSec = [math]::Round($totalSw.Elapsed.TotalSeconds, 2)
            Summary = "Passed in $($totalSw.Elapsed.TotalSeconds.ToString('0.0'))s ($suiteDesc)"
            Diagnostics = ""
        }
    } finally {
        if (Test-Path -LiteralPath $isoHome) {
            Remove-Item -LiteralPath $isoHome -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

function Assert-StagedMatchesAuthorizedSnapshot {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspacePath,
        [Parameter(Mandatory = $true)][object]$AuthorizedSnapshot,
        [Parameter(Mandatory = $true)][object]$PostStageSnapshot
    )
    if ($PostStageSnapshot.ExcludedStagedPaths.Count -gt 0) {
        return [pscustomobject]@{ Ok = $false; Reason = "EXCLUDED_FILE_STAGED"; Detail = ($PostStageSnapshot.ExcludedStagedPaths -join ", ") }
    }
    if ($PostStageSnapshot.UnstagedPaths.Count -gt 0 -or $PostStageSnapshot.UntrackedPaths.Count -gt 0) {
        return [pscustomobject]@{ Ok = $false; Reason = "UNEXPECTED_UNSTAGED_REMAINING"; Detail = "unstaged=$($PostStageSnapshot.UnstagedPaths -join ', ') untracked=$($PostStageSnapshot.UntrackedPaths -join ', ')" }
    }

    # Exact staged path set must match approved eligible path set (ordinal)
    $authSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::Ordinal)
    foreach ($p in $AuthorizedSnapshot.EligiblePaths) { [void]$authSet.Add($p) }
    $postSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::Ordinal)
    foreach ($p in $PostStageSnapshot.StagedPaths) { [void]$postSet.Add($p) }
    foreach ($p in $PostStageSnapshot.StagedPaths) {
        if (-not $authSet.Contains($p)) {
            return [pscustomobject]@{ Ok = $false; Reason = "UNEXPECTED_STAGED_PATH"; Detail = $p }
        }
    }
    foreach ($p in $AuthorizedSnapshot.EligiblePaths) {
        if (-not $postSet.Contains($p)) {
            return [pscustomobject]@{ Ok = $false; Reason = "MISSING_EXPECTED_STAGED_PATH"; Detail = $p }
        }
    }

    # Verify staged blob SHA of every non-deleted entry against authorized snapshot
    foreach ($item in $AuthorizedSnapshot.Eligible) {
        $p = $item.RelPath
        $idxKey = "$p|0"
        if ($item.WorktreeState -eq "DELETED") {
            if ($PostStageSnapshot.IndexMap.Contains($idxKey)) {
                return [pscustomobject]@{ Ok = $false; Reason = "DELETED_FILE_STILL_IN_INDEX"; Detail = $p }
            }
            continue
        }
        if (-not $PostStageSnapshot.IndexMap.Contains($idxKey)) {
            return [pscustomobject]@{ Ok = $false; Reason = "STAGED_ENTRY_MISSING_FROM_INDEX"; Detail = $p }
        }
        $actualBlob = $PostStageSnapshot.IndexMap[$idxKey].BlobSha
        $expectedBlob = if ($item.IsStaged -and $item.IndexBlobSha -ne "ABSENT") {
            $item.IndexBlobSha
        } else {
            Get-GitExpectedBlobSha -WorkspacePath $WorkspacePath -RelPath $p
        }
        if ($actualBlob -ne $expectedBlob) {
            return [pscustomobject]@{ Ok = $false; Reason = "STAGED_BLOB_MISMATCH"; Detail = "$p (expected=$expectedBlob, actual=$actualBlob)" }
        }
    }
    return [pscustomobject]@{ Ok = $true; Reason = ""; Detail = "" }
}

$paths = Get-UltronPaths
$effMain = if ([string]::IsNullOrWhiteSpace($MainDir)) { $paths.MainDir } else { $MainDir }
$effAg = if ([string]::IsNullOrWhiteSpace($AntigravityDir)) { $paths.AntigravityDir } else { $AntigravityDir }
$effCx = if ([string]::IsNullOrWhiteSpace($CodexDir)) { $paths.CodexDir } else { $CodexDir }
$effRemote = if ([string]::IsNullOrWhiteSpace($ExpectedRemote)) { $paths.ExpectedRemote } else { $ExpectedRemote }

$mainBody = {
    $overallErrors = 0
    $modeLabel = if ($DryRun) { "DRYRUN" } elseif ($FetchOnly) { "FETCH_ONLY" } else { "LIVE" }
    Write-SyncLog -Level "INFO" -Message "=== Scheduled 3h ULTRON Git Sync Started (Mode=$modeLabel, SecondaryQuietSeconds=${SettleSeconds}s, TestTimeout=${TestTimeoutSeconds}s) ==="

    # Fetch remote updates safely (skipped completely in DryRun!)
    $fetchStatus = "SKIPPED_DRYRUN"
    $fetchOk = $false
    if (-not $DryRun) {
        $mainPre = Get-WorkspaceGitState -Name "Main" -Path $effMain -ExpectedBranch "main" -ExpectedRemote $effRemote
        if (-not $mainPre.IsGitRepo -or -not $mainPre.TopLevelValid -or -not $mainPre.RemoteValid) {
            $fetchStatus = "FAILED_INVALID_MAIN_REPO"
            Write-SyncLog -Level "ERROR" -Message "workspace=Main branch=$($mainPre.Branch) fetch=$fetchStatus error='$($mainPre.Error) remote=$($mainPre.RemoteUrl)'"
            $overallErrors++
        } elseif ($mainPre.HasActiveOp) {
            $fetchStatus = "POSTPONED_MAIN_ACTIVE_OP"
            Write-SyncLog -Level "CONFLICT" -Message "workspace=Main branch=main fetch=$fetchStatus reason=UNRESOLVED_GIT_OPERATION"
            $overallErrors++
        } elseif ($mainPre.HasIndexLock) {
            $fetchStatus = "POSTPONED_MAIN_INDEX_LOCK"
            Write-SyncLog -Level "POSTPONE" -Message "workspace=Main branch=main fetch=$fetchStatus reason=INDEX_LOCK_ACTIVE"
        } else {
            $fetchRes = Invoke-SafeFetchOrigin -RepoDir $effMain
            if ($fetchRes.ExitCode -eq 0) {
                $fetchOk = $true
                $fetchStatus = "OK"
                Write-SyncLog -Level "INFO" -Message "fetch=OK remote=$effRemote"
            } else {
                $fetchStatus = "FAILED"
                Write-SyncLog -Level "ERROR" -Message "fetch=FAILED reason=NETWORK_OR_AUTH detail='$($fetchRes.Output)' — continuing local read-only checks."
                $overallErrors++
            }
        }
        if ($FetchOnly) {
            Write-SyncLog -Level "INFO" -Message "=== FetchOnly Completed (fetch=$fetchStatus, Errors=$overallErrors) ==="
            return $overallErrors
        }
    } else {
        Write-SyncLog -Level "DRYRUN" -Message "fetch=SKIPPED_DRYRUN (no network, refs, index, working tree, bytecode, or session mutations)"
    }

    $targets = @(
        @{ Name = "Antigravity"; Path = $effAg; Branch = "feature/llm-improvements"; IsMain = $false },
        @{ Name = "Codex"; Path = $effCx; Branch = "feature/voice-ui"; IsMain = $false },
        @{ Name = "Main"; Path = $effMain; Branch = "main"; IsMain = $true }
    )

    foreach ($t in $targets) {
        $name = $t.Name
        $ws = $t.Path
        $branch = $t.Branch
        $isMain = [bool]$t.IsMain

        try {
            # 1-2. Verify workspace, repository, top-level, remote, and branch
            $st = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch -ExpectedRemote $effRemote
            if (-not $st.IsGitRepo) {
                Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch fetch=$fetchStatus reason=INVALID_REPO error='$($st.Error)'"
                $overallErrors++
                continue
            }
            if (-not $st.TopLevelValid -or -not $st.RemoteValid -or -not $st.BranchValid) {
                Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$($st.Branch) expected_branch=$branch top_valid=$($st.TopLevelValid) remote_valid=$($st.RemoteValid) fetch=$fetchStatus reason=WORKSPACE_MISMATCH"
                $overallErrors++
                continue
            }

            # 3-4. Session inspection (feature workspaces only; Main never uses auto-commit sessions)
            $sessStateName = "n/a"
            $sessReady = $false
            $sessObj = $null
            if (-not $isMain) {
                $sessInfo = Get-UltronSessionState -Workspace $name -SessionsDir $SessionsDir
                $sessStateName = $sessInfo.State
                $sessReady = $sessInfo.ReadyForAutoCommit
                $sessObj = $sessInfo.Session

                if (-not $sessInfo.Valid) {
                    Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus reason=CORRUPT_SESSION_MARKER detail='$($sessInfo.Error)'"
                    $overallErrors++
                    continue
                }
                if ($sessInfo.State -eq "active") {
                    Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$branch session=active session_id=$($sessObj.session_id) windows=$($sessObj.window_count) fetch=$fetchStatus reason=SESSION_ACTIVE"
                    continue
                }
            }

            if ($st.HasActiveOp) {
                $cList = $st.Conflicts -join ", "
                Write-SyncLog -Level "CONFLICT" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus merge=$($st.InMerge) rebase=$($st.InRebase) cherry=$($st.InCherryPick) revert=$($st.InRevert) bisect=$($st.InBisect) conflicts='$cList' reason=UNRESOLVED_GIT_OPERATION"
                $overallErrors++
                continue
            }
            if ($st.HasIndexLock) {
                Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus reason=INDEX_LOCK_ACTIVE lock='$($st.GitDir)\index.lock'"
                continue
            }

            $snap = Get-WorkspaceSnapshot -WorkspacePath $ws
            $candidateFiles = @($snap.EligiblePaths)
            $excludedFiles = @($snap.ExcludedPaths)
            $committedThisCycle = $false

            if ($candidateFiles.Count -gt 0 -or $excludedFiles.Count -gt 0 -or $snap.ExcludedStagedPaths.Count -gt 0) {
                if ($candidateFiles.Count -gt 0 -or $snap.ExcludedStagedPaths.Count -gt 0) {
                    if ($isMain) {
                        Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$branch session=n/a fetch=$fetchStatus detected=$($candidateFiles.Count) excluded=$($excludedFiles.Count) reason=MAIN_PROTECTED_NO_AUTO_COMMIT"
                        continue
                    }
                    if ($sessStateName -eq "recovered") {
                        Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$branch session=recovered fetch=$fetchStatus detected=$($candidateFiles.Count) excluded=$($excludedFiles.Count) reason=SESSION_RECOVERED_REVIEW_REQUIRED"
                        continue
                    }
                    if (-not ($sessStateName -eq "completed" -and $sessReady)) {
                        Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$branch session=$sessStateName ready=$sessReady fetch=$fetchStatus detected=$($candidateFiles.Count) excluded=$($excludedFiles.Count) reason=NO_COMPLETION_SIGNAL"
                        continue
                    }
                    if ($snap.ExcludedStagedPaths.Count -gt 0) {
                        Write-SyncLog -Level "SECURITY" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) reason=EXCLUDED_FILE_STAGED files='$($snap.ExcludedStagedPaths -join ', ')' action=ABORT_COMMIT_AND_PUSH"
                        $overallErrors++
                        continue
                    }
                    if ($snap.PartialStaged.Count -gt 0) {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) reason=PARTIAL_STAGING_DETECTED files='$($snap.PartialStaged -join ', ')' action=ABORT_COMMIT_AND_PUSH"
                        $overallErrors++
                        continue
                    }

                    # 5-6. Verify completed HEAD, workspace path, branch, full snapshot & staged state
                    $normWs = Get-NormalizedFullPath -Path $ws
                    if ([string]$sessObj.branch -ne $branch -or ((Get-NormalizedFullPath -Path ([string]$sessObj.workspace_path)) -ine $normWs)) {
                        Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) reason=SESSION_WORKSPACE_OR_BRANCH_MISMATCH"
                        $overallErrors++
                        continue
                    }
                    if ([string]$sessObj.completed_head_sha -ne $st.HeadFullSha -or [string]$sessObj.completed_dirty_digest -ne $snap.SnapshotDigest) {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) fetch=$fetchStatus detected=$($candidateFiles.Count) reason=CHANGED_AFTER_COMPLETION"
                        continue
                    }
                    if ([string]$sessObj.completed_staged_digest -ne $snap.StagedDigest) {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) fetch=$fetchStatus reason=UNEXPECTED_STAGED_CONTENT"
                        $overallErrors++
                        continue
                    }

                    # Secondary safety quiet-period guard (NEVER authorizes a commit alone!)
                    if ($SettleSeconds -gt 0) {
                        $cutoff = (Get-Date).ToUniversalTime().AddSeconds(-$SettleSeconds)
                        $recent = @()
                        foreach ($item in $snap.Eligible) {
                            if (Test-Path -LiteralPath $item.FullPath -PathType Leaf) {
                                try {
                                    if ((Get-Item -LiteralPath $item.FullPath).LastWriteTimeUtc -gt $cutoff) {
                                        $recent += $item.RelPath
                                    }
                                } catch {}
                            }
                        }
                        if ($recent.Count -gt 0) {
                            Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) fetch=$fetchStatus recent='$($recent -join ', ')' reason=SECONDARY_QUIET_PERIOD_${SettleSeconds}S"
                            continue
                        }
                    }

                    Write-SyncLog -Level "INFO" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) fetch=$fetchStatus detected=$($candidateFiles.Count) excluded=$($excludedFiles.Count) files='$($candidateFiles -join ', ')'"

                    # 8. Secret scan (never prints matched secret text)
                    $secretHits = Find-SecretInFiles -WorkspacePath $ws -RelPaths $candidateFiles
                    if ($secretHits.Count -gt 0) {
                        Write-SyncLog -Level "SECURITY" -Message "workspace=$name branch=$branch session=completed fetch=$fetchStatus reason=SECRET_DETECTED hits='$($secretHits -join '; ')' action=ABORT_COMMIT_AND_PUSH"
                        $overallErrors++
                        continue
                    }

                    if ($DryRun) {
                        $dryMsg = Get-MeaningfulCommitMessage -AgentName $name -RelPaths $candidateFiles
                        Write-SyncLog -Level "DRYRUN" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) fetch=$fetchStatus action=WOULD_RUN_TESTS_COMMIT_AND_PUSH msg='$dryMsg' files=$($candidateFiles.Count) excluded=$($excludedFiles.Count)"
                        continue
                    }

                    if (-not $fetchOk) {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=completed fetch=$fetchStatus reason=OFFLINE_SKIP_COMMIT_AND_PUSH"
                        continue
                    }

                    # 9. Run isolated timed tests in workspace's .venv
                    $testRes = Invoke-WorkspaceTests -WorkspacePath $ws -AgentName $name -RunFull:$FullTests -TimeoutSeconds $TestTimeoutSeconds
                    Write-SyncLog -Level "TEST" -Message "workspace=$name branch=$branch suite='$($testRes.Suite)' duration=$($testRes.DurationSec)s timed_out=$($testRes.TimedOut) ok=$($testRes.Ok) result='$($testRes.Summary)' diag='$($testRes.Diagnostics)'"
                    if (-not $testRes.Ok) {
                        $failReason = if ($testRes.TimedOut) { "TEST_TIMED_OUT" } else { "TEST_FAILED" }
                        Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch session=completed reason=$failReason action=ABORT_COMMIT_AND_PUSH"
                        $overallErrors++
                        continue
                    }

                    # 10-12. Recalculate snapshot after tests — abort if ANYTHING changed during tests!
                    $snapAfterTests = Get-WorkspaceSnapshot -WorkspacePath $ws
                    $stAfterTests = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch -ExpectedRemote $effRemote
                    if ($snapAfterTests.SnapshotDigest -ne $snap.SnapshotDigest -or $snapAfterTests.StagedDigest -ne $snap.StagedDigest -or $stAfterTests.HeadFullSha -ne $st.HeadFullSha) {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) reason=SNAPSHOT_CHANGED_DURING_TESTS action=ABORT_COMMIT_AND_PUSH"
                        $overallErrors++
                        continue
                    }

                    # 13-14. Global lock already held; revalidate session + Git state before staging
                    $sessPreStage = Get-UltronSessionState -Workspace $name -SessionsDir $SessionsDir
                    if (-not $sessPreStage.Valid -or $sessPreStage.State -ne "completed" -or -not $sessPreStage.ReadyForAutoCommit -or [string]$sessPreStage.Session.session_id -ne [string]$sessObj.session_id) {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch reason=SESSION_CHANGED_BEFORE_STAGE action=ABORT_COMMIT"
                        $overallErrors++
                        continue
                    }
                    if ($stAfterTests.HasIndexLock -or $stAfterTests.HasActiveOp -or -not $stAfterTests.BranchValid -or -not $stAfterTests.RemoteValid) {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch reason=REPO_STATE_CHANGED_BEFORE_STAGE action=ABORT_COMMIT"
                        $overallErrors++
                        continue
                    }

                    # 15. Stage ONLY approved non-staged candidate files (never git add -A or .)
                    $toAdd = @($snap.Eligible | Where-Object { -not $_.IsStaged -or $_.IsUnstaged } | ForEach-Object { $_.RelPath })
                    if ($toAdd.Count -gt 0) {
                        $addRes = Invoke-GitCapture -RepoDir $ws -Args (@("add", "--") + $toAdd)
                        if ($addRes.ExitCode -ne 0) {
                            Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch session=completed reason=GIT_ADD_FAILED detail='$($addRes.Output)'"
                            $overallErrors++
                            continue
                        }
                    }

                    # 16-19. Verify exact staged path list, staged blob SHAs, and zero excluded/extra changes
                    $postStageSnap = Get-WorkspaceSnapshot -WorkspacePath $ws
                    $stageCheck = Assert-StagedMatchesAuthorizedSnapshot -WorkspacePath $ws -AuthorizedSnapshot $snap -PostStageSnapshot $postStageSnap
                    if (-not $stageCheck.Ok) {
                        Write-SyncLog -Level "SECURITY" -Message "workspace=$name branch=$branch session=completed reason=$($stageCheck.Reason) detail='$($stageCheck.Detail)' action=ABORT_COMMIT_NO_UNSTAGE"
                        $overallErrors++
                        continue
                    }

                    # 20. Final session authorization revalidation immediately before commit
                    $sessPreCommit = Get-UltronSessionState -Workspace $name -SessionsDir $SessionsDir
                    if (-not $sessPreCommit.Valid -or $sessPreCommit.State -ne "completed" -or -not $sessPreCommit.ReadyForAutoCommit -or
                        [string]$sessPreCommit.Session.session_id -ne [string]$sessObj.session_id -or
                        [string]$sessPreCommit.Session.completed_head_sha -ne $st.HeadFullSha -or
                        [string]$sessPreCommit.Session.completed_dirty_digest -ne $snap.SnapshotDigest) {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch reason=SESSION_AUTH_CHANGED_BEFORE_COMMIT action=ABORT_COMMIT"
                        $overallErrors++
                        continue
                    }

                    # 21-22. Commit approved staged snapshot
                    if ($postStageSnap.StagedPaths.Count -gt 0) {
                        $msg = Get-MeaningfulCommitMessage -AgentName $name -RelPaths $postStageSnap.StagedPaths
                        $commitRes = Invoke-GitCapture -RepoDir $ws -Args @("commit", "-m", $msg)
                        if ($commitRes.ExitCode -ne 0) {
                            Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch session=completed reason=GIT_COMMIT_FAILED detail='$($commitRes.Output)'"
                            $overallErrors++
                            continue
                        }
                        $newShortSha = (Invoke-GitCapture -RepoDir $ws -Args @("rev-parse", "--short", "HEAD")).Output
                        $newFullSha = (Invoke-GitCapture -RepoDir $ws -Args @("rev-parse", "HEAD")).Output

                        # 23. Strict compare-and-update session authorization — CHECK return value!
                        $casCommit = Update-UltronSessionCommittedHead `
                            -Workspace $name `
                            -ExpectedSessionId ([string]$sessObj.session_id) `
                            -ExpectedPreviousHeadSha $st.HeadFullSha `
                            -ExpectedCompletionDigest $snap.SnapshotDigest `
                            -ExpectedBranch $branch `
                            -ExpectedWorkspacePath $ws `
                            -NewHeadFullSha $newFullSha `
                            -SessionsDir $SessionsDir
                        if (-not $casCommit.Ok) {
                            Write-SyncLog -Level "RECOVERY_REQUIRED" -Message "workspace=$name branch=$branch session_id=$($sessObj.session_id) commit=$newFullSha reason=SESSION_CAS_UPDATE_FAILED_AFTER_COMMIT detail='$($casCommit.Error)' action=DO_NOT_PUSH_MANUAL_RECOVERY"
                            $overallErrors++
                            continue
                        }
                        $sessObj = $casCommit.Session
                        $committedThisCycle = $true

                        # 24. Verify commit & clean working tree
                        $postCommitSt = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch -ExpectedRemote $effRemote
                        $postCommitSnap = Get-WorkspaceSnapshot -WorkspacePath $ws
                        if ($postCommitSt.HeadFullSha -ne $newFullSha -or $postCommitSnap.Eligible.Count -gt 0 -or $postCommitSnap.StagedPaths.Count -gt 0) {
                            Write-SyncLog -Level "RECOVERY_REQUIRED" -Message "workspace=$name branch=$branch commit=$newFullSha reason=POST_COMMIT_VERIFICATION_FAILED eligible=$($postCommitSnap.Eligible.Count) staged=$($postCommitSnap.StagedPaths.Count) action=DO_NOT_PUSH"
                            $overallErrors++
                            continue
                        }
                        Write-SyncLog -Level "COMMIT" -Message "workspace=$name branch=$branch session=completed session_id=$($sessObj.session_id) commit=$newShortSha full_sha=$newFullSha msg='$msg' files=$($postStageSnap.StagedPaths.Count)"
                    }
                } else {
                    Write-SyncLog -Level "INFO" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus detected=0 excluded=$($excludedFiles.Count) reason=ONLY_EXCLUDED_FILES"
                }
            } else {
                Write-SyncLog -Level "INFO" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus detected=0 excluded=0 status=CLEAN"
            }

            if ($DryRun) {
                $stDry = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch -ExpectedRemote $effRemote
                Write-SyncLog -Level "DRYRUN" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus head=$($stDry.HeadSha) unpushed=$($stDry.UnpushedCommits) behind_remote=$($stDry.BehindRemote) behind_main=$($stDry.BehindMain)"
                continue
            }

            if (-not $fetchOk) {
                Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus reason=OFFLINE_LOCAL_WORK_INTACT"
                continue
            }

            $stPost = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch -ExpectedRemote $effRemote
            if ($stPost.HasIndexLock -or $stPost.HasActiveOp) {
                Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus reason=LOCK_OR_OP_BEFORE_SYNC"
                continue
            }

            # Safe fast-forward only on clean idle workspace with zero local unpushed commits
            if ($stPost.DirtyCount -eq 0 -and $stPost.HasRemoteBranch -and $stPost.BehindRemote -gt 0) {
                if ($stPost.UnpushedCommits -eq 0) {
                    $ff = Invoke-GitCapture -RepoDir $ws -Args @("merge", "--ff-only", "origin/$branch")
                    if ($ff.ExitCode -ne 0) {
                        Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus reason=FF_REMOTE_BRANCH_FAILED detail='$($ff.Output)'"
                        $overallErrors++
                        continue
                    }
                    Write-SyncLog -Level "SYNC" -Message "workspace=$name branch=$branch session=$sessStateName action=FF_ORIGIN_BRANCH behind=$($stPost.BehindRemote)"
                } else {
                    Write-SyncLog -Level "CONFLICT" -Message "workspace=$name branch=$branch session=$sessStateName reason=REMOTE_BRANCH_DIVERGED unpushed=$($stPost.UnpushedCommits) behind=$($stPost.BehindRemote)"
                    $overallErrors++
                    continue
                }
            }

            # Safe fast-forward integration of origin/main on clean idle feature workspace
            $stMainChk = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch -ExpectedRemote $effRemote
            if (-not $isMain -and $stMainChk.DirtyCount -eq 0 -and $stMainChk.HasOriginMain -and $stMainChk.BehindMain -gt 0) {
                if ($stMainChk.AheadMain -eq 0) {
                    $ffm = Invoke-GitCapture -RepoDir $ws -Args @("merge", "--ff-only", "origin/main")
                    if ($ffm.ExitCode -eq 0) {
                        Write-SyncLog -Level "SYNC" -Message "workspace=$name branch=$branch session=$sessStateName action=FF_ORIGIN_MAIN main_sha=$($stMainChk.OriginMainSha)"
                    } else {
                        Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=$sessStateName reason=ORIGIN_MAIN_REQUIRES_MANUAL_SYNC main_sha=$($stMainChk.OriginMainSha)"
                    }
                } else {
                    Write-SyncLog -Level "INFO" -Message "workspace=$name branch=$branch session=$sessStateName note=BEHIND_ORIGIN_MAIN_USE_SYNC_SCRIPT behind_main=$($stMainChk.BehindMain) ahead_main=$($stMainChk.AheadMain)"
                }
            }

            # 25. Separately authorized ordinary push pipeline (never force, never Main)
            $stPush = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch -ExpectedRemote $effRemote
            if ($stPush.UnpushedCommits -gt 0 -or (-not $stPush.HasRemoteBranch -and $stPush.AheadMain -gt 0)) {
                if ($isMain) {
                    Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$branch unpushed=$($stPush.UnpushedCommits) reason=MAIN_PROTECTED_NO_AUTO_PUSH"
                    continue
                }
                $sessPush = Get-UltronSessionState -Workspace $name -SessionsDir $SessionsDir
                if (-not $sessPush.Valid -or $sessPush.State -ne "completed" -or -not $sessPush.ReadyForAutoCommit) {
                    Write-SyncLog -Level "SKIP" -Message "workspace=$name branch=$branch session=$($sessPush.State) ready=$($sessPush.ReadyForAutoCommit) unpushed=$($stPush.UnpushedCommits) reason=UNPUSHED_WITHOUT_COMPLETION_SIGNAL"
                    continue
                }
                if ($stPush.BehindRemote -gt 0) {
                    Write-SyncLog -Level "CONFLICT" -Message "workspace=$name branch=$branch session=completed unpushed=$($stPush.UnpushedCommits) behind=$($stPush.BehindRemote) reason=REMOTE_BRANCH_DIVERGED action=NO_FORCE_PUSH"
                    $overallErrors++
                    continue
                }
                if ([string]$sessPush.Session.completed_head_sha -ne $stPush.HeadFullSha -or [string]$sessPush.Session.branch -ne $branch -or ((Get-NormalizedFullPath -Path ([string]$sessPush.Session.workspace_path)) -ine (Get-NormalizedFullPath -Path $ws))) {
                    Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=completed session_id=$($sessPush.Session.session_id) unpushed=$($stPush.UnpushedCommits) reason=HEAD_OR_IDENTITY_MISMATCH_BEFORE_PUSH"
                    $overallErrors++
                    continue
                }
                $snapBeforePush = Get-WorkspaceSnapshot -WorkspacePath $ws
                if ($snapBeforePush.Eligible.Count -gt 0 -or $snapBeforePush.StagedPaths.Count -gt 0 -or $stPush.HasActiveOp -or $stPush.HasIndexLock) {
                    Write-SyncLog -Level "POSTPONE" -Message "workspace=$name branch=$branch session=completed reason=DIRTY_OR_LOCKED_BEFORE_PUSH"
                    $overallErrors++
                    continue
                }

                if (-not $committedThisCycle) {
                    $pushTest = Invoke-WorkspaceTests -WorkspacePath $ws -AgentName $name -RunFull:$FullTests -TimeoutSeconds $TestTimeoutSeconds
                    Write-SyncLog -Level "TEST" -Message "workspace=$name branch=$branch suite='$($pushTest.Suite)' duration=$($pushTest.DurationSec)s timed_out=$($pushTest.TimedOut) ok=$($pushTest.Ok) result='$($pushTest.Summary)' diag='$($pushTest.Diagnostics)'"
                    if (-not $pushTest.Ok) {
                        Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch session=completed reason=$(if ($pushTest.TimedOut) { 'TEST_TIMED_OUT_BEFORE_PUSH' } else { 'TEST_FAILED_BEFORE_PUSH' })"
                        $overallErrors++
                        continue
                    }
                }

                $pushRes = Invoke-GitCapture -RepoDir $ws -Args @("push", "-u", "origin", $branch)
                if ($pushRes.ExitCode -ne 0) {
                    $pushReason = if ($pushRes.Output -match "non-fast-forward|fetch first|rejected") { "REMOTE_REJECTED_OR_DIVERGED" } else { "PUSH_FAILED" }
                    Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch session=completed push=FAILED reason=$pushReason detail='$($pushRes.Output)'"
                    $overallErrors++
                    continue
                }

                $ver = Test-RemoteBranchSha -RepoDir $ws -Branch $branch -ExpectedFullSha $stPush.HeadFullSha
                if (-not $ver.Verified) {
                    Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch session=completed push=OK remote_verify=FAILED detail='$($ver.Error)'"
                    $overallErrors++
                    continue
                }

                $syncCas = Complete-UltronSessionAutoSync `
                    -Workspace $name `
                    -ExpectedSessionId ([string]$sessPush.Session.session_id) `
                    -ExpectedAuthorizedCommitSha $stPush.HeadFullSha `
                    -ExpectedBranch $branch `
                    -ExpectedWorkspacePath $ws `
                    -SessionsDir $SessionsDir
                if (-not $syncCas.Ok) {
                    Write-SyncLog -Level "RECOVERY_REQUIRED" -Message "workspace=$name branch=$branch session_id=$($sessPush.Session.session_id) commit=$($stPush.HeadFullSha) push=OK remote_verify=OK session_update=FAILED detail='$($syncCas.Error)'"
                    $overallErrors++
                    continue
                }

                Write-SyncLog -Level "PUSH" -Message "workspace=$name branch=$branch session=completed session_id=$($sessPush.Session.session_id) commit=$($stPush.HeadSha) push=OK remote_verify=OK session_update=OK remote_sha=$($ver.RemoteSha.Substring(0,7))"
            } else {
                Write-SyncLog -Level "OK" -Message "workspace=$name branch=$branch session=$sessStateName fetch=$fetchStatus head=$($stPush.HeadSha) push=NONE remote_verify=IN_SYNC"
            }
        } catch {
            Write-SyncLog -Level "ERROR" -Message "workspace=$name branch=$branch reason=UNHANDLED_EXCEPTION detail='$($_.Exception.Message)'"
            $overallErrors++
            continue
        }
    }

    Write-SyncLog -Level "INFO" -Message "=== Scheduled 3h ULTRON Git Sync Completed (Errors=$overallErrors) ==="
    return $overallErrors
}

if ($DryRun) {
    # DryRun never creates, opens, or modifies global lock files!
    $errs = & $mainBody
    if ($errs -gt 0) { exit 1 }
    exit 0
}

try {
    $errs = Invoke-WithGlobalGitLock -LocksDir $LocksDir -NonBlocking -Operation $(if ($FetchOnly) { "fetch_only" } else { "auto_sync" }) -Action $mainBody
    if ($errs -gt 0) { exit 1 }
    exit 0
} catch {
    if ($_.Exception.Data.Contains("UltronLockContention")) {
        Write-SyncLog -Level "SKIP" -Message "reason=GLOBAL_LOCK_ACTIVE detail='$($_.Exception.Message)'"
        exit 0
    }
    Write-SyncLog -Level "ERROR" -Message "reason=FATAL_LOCK_OR_RUNTIME_ERROR detail='$($_.Exception.Message)'"
    exit 1
}
