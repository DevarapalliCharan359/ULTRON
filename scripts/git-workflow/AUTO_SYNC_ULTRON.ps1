<#
.SYNOPSIS
    Automated 12-hour Git & GitHub synchronization for ULTRON workspaces (Main, Antigravity, Codex).
.DESCRIPTION
    Safely detects changes, postpones if an agent is actively editing, scans for secrets and excluded files,
    runs automated tests in each workspace's isolated .venv, commits verified changes with meaningful messages,
    merges remote updates non-destructively, pushes to origin, and records bounded structured logs.
#>
param(
    [int]$SettleSeconds = 120,
    [int]$MaxLogBytes = 2097152,
    [string]$LogPath = (Join-Path $env:USERPROFILE ".ultron\logs\git_sync.log"),
    [switch]$FullTests,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$logDir = Split-Path -Parent $LogPath
if (-not (Test-Path -LiteralPath $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}
$lockPath = Join-Path $logDir "ultron_git_sync.lock"

function Write-SyncLog {
    param(
        [string]$Level,
        [string]$Message
    )
    if (Test-Path -LiteralPath $LogPath -PathType Leaf) {
        try {
            if ((Get-Item -LiteralPath $LogPath).Length -ge $MaxLogBytes) {
                $rot = "$LogPath.1"
                if (Test-Path -LiteralPath $rot) { Remove-Item -LiteralPath $rot -Force -ErrorAction SilentlyContinue }
                Move-Item -LiteralPath $LogPath -Destination $rot -Force
            }
        } catch {}
    }
    $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Level, $Message
    Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
    if (-not [Console]::IsOutputRedirected -or $env:ULTRON_SYNC_ECHO -eq "1") {
        Write-Output $line
    }
}

function Test-ExcludedRelativePath {
    param([string]$RelPath)
    $norm = ($RelPath -replace "\\", "/").TrimStart("./")
    if ($norm -match "(^|/)\.venv/|(^|/)__pycache__/|\.py[cod]$|\.env($|\.)|\.(?:key|pem|pfx|p12|tmp|bak|db|sqlite|sqlite3)$|(^|/)(?:dist|build|outputs)/") {
        return $true
    }
    if ($norm -match "\.log$" -and $norm -notmatch "CODEX_ACTIVITY_LOG\.txt") {
        return $true
    }
    return $false
}

function Find-SecretInFiles {
    param(
        [string]$WorkspacePath,
        [string[]]$RelPaths
    )
    $patterns = @(
        "AIza[0-9A-Za-z\-_]{30,}",
        "sk-ant-[A-Za-z0-9\-_]{20,}",
        "sk-[A-Za-z0-9\-_]{24,}",
        "ghp_[A-Za-z0-9]{25,}",
        "github_pat_[A-Za-z0-9_]{30,}",
        "AKIA[0-9A-Z]{16}",
        "-----BEGIN [A-Z ]*PRIVATE KEY-----",
        "(?i)(?:api_key|app_password|secret_key|password)\s*=\s*[`"'][^`"'\s]{6,}[`"']"
    )
    $hits = @()
    foreach ($rel in $RelPaths) {
        if ($rel -match "\.(?:png|jpg|jpeg|gif|ico|webp|mp3|wav|exe|lnk|bundle|jsonl)$") { continue }
        $full = Join-Path $WorkspacePath $rel
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { continue }
        try {
            $raw = [System.IO.File]::ReadAllText($full)
            foreach ($pat in $patterns) {
                if ($raw -match $pat) {
                    $hits += "$rel ($pat)"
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
    if ($joined -match "ultron/core/(?:brain|cognition|llm_providers|telemetry|memory|butler|subconscious|rag)\.py") {
        return "Automated sync: AI performance improvements"
    }
    return "Automated sync: ULTRON maintenance"
}

function Invoke-WorkspaceTests {
    param(
        [string]$WorkspacePath,
        [string]$AgentName,
        [bool]$RunFull
    )
    $py = Join-Path $WorkspacePath ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        return [pscustomobject]@{ Ok = $false; Summary = "Missing .venv Python at $py" }
    }
    $prevQpa = $env:QT_QPA_PLATFORM
    $prevPref = $ErrorActionPreference
    $env:QT_QPA_PLATFORM = "offscreen"
    $ErrorActionPreference = 'Continue'
    Push-Location $WorkspacePath
    try {
        $compOut = & $py -m compileall -q ultron tests 2>&1
        if ($LASTEXITCODE -ne 0) {
            return [pscustomobject]@{ Ok = $false; Summary = "compileall failed: $compOut" }
        }
        if ($RunFull) {
            $testArgs = @("-m", "unittest", "discover", "-s", "tests", "-q")
            $suiteDesc = "full unittest discover"
        } elseif ($AgentName -eq "Codex") {
            $testArgs = @("-m", "unittest", "tests.test_animation_system", "tests.test_ultron.TestSafety", "tests.test_ultron.TestAudioAndVoice", "-q")
            $suiteDesc = "animation + safety + audio"
        } elseif ($AgentName -eq "Main") {
            $testArgs = @(
                "-m", "unittest",
                "tests.test_animation_system",
                "tests.test_ultron.TestSafety",
                "tests.test_ultron.TestPersistentMemorySystem",
                "tests.test_ultron.TestCognitiveSafetyAndDatasets",
                "-q"
            )
            $suiteDesc = "main baseline (animation + safety + memory + cognitive)"
        } else {
            $testArgs = @(
                "-m", "unittest",
                "tests.test_animation_system",
                "tests.test_ultron.TestSafety",
                "tests.test_ultron.TestLowLatencyHumanConversation",
                "tests.test_ultron.TestNextGenIntelligenceAndPerformance",
                "tests.test_ultron.TestPersistentMemorySystem",
                "tests.test_ultron.TestCognitiveSafetyAndDatasets",
                "-q"
            )
            $suiteDesc = "core + safety + cognitive + next-gen + memory + animation"
        }
        $testOut = & $py @testArgs 2>&1
        $code = $LASTEXITCODE
        $tail = (($testOut | ForEach-Object { $_.ToString() }) | Select-Object -Last 6) -join " | "
        if ($code -ne 0) {
            return [pscustomobject]@{ Ok = $false; Summary = "Tests failed ($suiteDesc): $tail" }
        }
        return [pscustomobject]@{ Ok = $true; Summary = "Passed ($suiteDesc)" }
    } finally {
        Pop-Location
        $env:QT_QPA_PLATFORM = $prevQpa
        $ErrorActionPreference = $prevPref
    }
}

# Acquire exclusive lock to prevent overlapping executions
$lockStream = $null
try {
    $lockStream = [System.IO.File]::Open($lockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
    $pidBytes = [System.Text.Encoding]::UTF8.GetBytes("PID=$PID Started=$(Get-Date -Format o)")
    $lockStream.SetLength(0)
    $lockStream.Write($pidBytes, 0, $pidBytes.Length)
    $lockStream.Flush()
} catch {
    Write-SyncLog -Level "SKIP" -Message "Another synchronization process is already running (lock active at $lockPath)."
    exit 0
}

$overallErrors = 0
try {
    $paths = Get-UltronPaths
    Write-SyncLog -Level "INFO" -Message "=== Scheduled ULTRON Git Sync Started (DryRun=$DryRun, SettleSeconds=${SettleSeconds}s) ==="

    $targets = @(
        @{ Name = "Antigravity"; Path = $paths.AntigravityDir; Branch = "feature/llm-improvements" },
        @{ Name = "Codex"; Path = $paths.CodexDir; Branch = "feature/voice-ui" },
        @{ Name = "Main"; Path = $paths.MainDir; Branch = "main" }
    )

    # Fetch remote once cleanly via Main
    $fetchMain = Invoke-SafeFetchOrigin -RepoDir $paths.MainDir
    if ($fetchMain.ExitCode -ne 0) {
        Write-SyncLog -Level "ERROR" -Message "Network/Auth fetch failed for origin: $($fetchMain.Output)"
        exit 1
    }

    foreach ($t in $targets) {
        $name = $t.Name
        $ws = $t.Path
        $branch = $t.Branch

        $st = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch
        if (-not $st.IsGitRepo) {
            Write-SyncLog -Level "ERROR" -Message "[$name] Invalid workspace: $($st.Error)"
            $overallErrors++
            continue
        }
        if (-not $st.RemoteValid -or -not $st.BranchValid) {
            Write-SyncLog -Level "SKIP" -Message "[$name] Remote or branch mismatch (Branch=$($st.Branch), Expected=$branch). Skipping safely."
            $overallErrors++
            continue
        }
        if ($st.InMerge -or $st.InRebase -or $st.InCherryPick -or $st.Conflicts.Count -gt 0) {
            $cList = $st.Conflicts -join ", "
            Write-SyncLog -Level "CONFLICT" -Message "[$name] Unresolved merge/rebase/conflict state detected ($cList). Manual resolution required; skipping."
            $overallErrors++
            continue
        }

        $gitDir = (Invoke-GitCapture -RepoDir $ws -Args @("rev-parse", "--git-dir")).Output
        if (-not [System.IO.Path]::IsPathRooted($gitDir)) {
            $gitDir = [System.IO.Path]::GetFullPath((Join-Path $ws $gitDir))
        }
        if (Test-Path -LiteralPath (Join-Path $gitDir "index.lock")) {
            Write-SyncLog -Level "POSTPONE" -Message "[$name] Git index.lock active (agent/git busy). Postponing cycle."
            continue
        }

        # Inspect changes (exclude ignored/temp/cache/secrets)
        $rawChanges = @(Invoke-GitCapture -RepoDir $ws -Args @("status", "--porcelain", "-uall")).Lines
        $candidateFiles = @()
        $excludedFiles = @()
        $recentlyEdited = @()
        $cutoff = (Get-Date).ToUniversalTime().AddSeconds(-$SettleSeconds)

        foreach ($line in $rawChanges) {
            if ($line.Length -lt 4) { continue }
            $xy = $line.Substring(0, 2)
            $rel = $line.Substring(3).Trim().Trim('"')
            if ($rel -match " -> (.+)$") { $rel = $Matches[1].Trim('"') }
            if (Test-ExcludedRelativePath -RelPath $rel) {
                $excludedFiles += $rel
                continue
            }
            $full = Join-Path $ws $rel
            if ((Test-Path -LiteralPath $full -PathType Leaf) -and $SettleSeconds -gt 0) {
                try {
                    if ((Get-Item -LiteralPath $full).LastWriteTimeUtc -gt $cutoff) {
                        $recentlyEdited += $rel
                    }
                } catch {}
            }
            $candidateFiles += $rel
        }

        if ($recentlyEdited.Count -gt 0) {
            Write-SyncLog -Level "POSTPONE" -Message "[$name] Active editing detected within last ${SettleSeconds}s ($($recentlyEdited -join ', ')). Postponing commit/push safely."
            continue
        }

        if ($candidateFiles.Count -gt 0) {
            Write-SyncLog -Level "INFO" -Message "[$name] Detected $($candidateFiles.Count) valid file(s): $($candidateFiles -join ', ')"
            if ($excludedFiles.Count -gt 0) {
                Write-SyncLog -Level "INFO" -Message "[$name] Excluded $($excludedFiles.Count) temp/cache/secret-type file(s)."
            }

            $secretHits = Find-SecretInFiles -WorkspacePath $ws -RelPaths $candidateFiles
            if ($secretHits.Count -gt 0) {
                Write-SyncLog -Level "SECURITY" -Message "[$name] Exposed secret/credential pattern detected in: $($secretHits -join '; '). Aborting commit."
                $overallErrors++
                continue
            }

            $testRes = Invoke-WorkspaceTests -WorkspacePath $ws -AgentName $name -RunFull:$FullTests
            Write-SyncLog -Level "TEST" -Message "[$name] $($testRes.Summary)"
            if (-not $testRes.Ok) {
                Write-SyncLog -Level "ERROR" -Message "[$name] Validation failed; skipping commit & push until next cycle."
                $overallErrors++
                continue
            }

            if ($DryRun) {
                $dryMsg = Get-MeaningfulCommitMessage -AgentName $name -RelPaths $candidateFiles
                Write-SyncLog -Level "DRYRUN" -Message "[$name] Would commit '$dryMsg' ($($candidateFiles.Count) files) and sync/push '$branch'."
                continue
            }

            $addRes = Invoke-GitCapture -RepoDir $ws -Args (@("add", "--") + $candidateFiles)
            if ($addRes.ExitCode -ne 0) {
                Write-SyncLog -Level "ERROR" -Message "[$name] git add failed: $($addRes.Output)"
                $overallErrors++
                continue
            }

            $stagedDiff = Invoke-GitCapture -RepoDir $ws -Args @("diff", "--cached", "--name-only")
            if ($stagedDiff.Lines.Count -gt 0) {
                $msg = Get-MeaningfulCommitMessage -AgentName $name -RelPaths $stagedDiff.Lines
                $commitRes = Invoke-GitCapture -RepoDir $ws -Args @("commit", "-m", $msg)
                if ($commitRes.ExitCode -ne 0) {
                    Write-SyncLog -Level "ERROR" -Message "[$name] git commit failed: $($commitRes.Output)"
                    $overallErrors++
                    continue
                }
                $newSha = (Invoke-GitCapture -RepoDir $ws -Args @("rev-parse", "--short", "HEAD")).Output
                Write-SyncLog -Level "COMMIT" -Message "[$name] Committed $newSha on '$branch' ('$msg')."
            }
        } else {
            Write-SyncLog -Level "INFO" -Message "[$name] Working tree clean; checking remote sync on '$branch'."
        }

        if ($DryRun) { continue }

        # Safely integrate remote branch updates if remote moved ahead
        $stPost = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch
        if ($stPost.HasRemoteBranch -and $stPost.BehindRemote -gt 0) {
            Write-SyncLog -Level "SYNC" -Message "[$name] Merging $($stPost.BehindRemote) remote commit(s) from origin/$branch..."
            $mg = Invoke-GitCapture -RepoDir $ws -Args @("merge", "--no-edit", "origin/$branch")
            if ($mg.ExitCode -ne 0) {
                $postConf = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch
                Write-SyncLog -Level "CONFLICT" -Message "[$name] Merge conflict with origin/$branch ($($postConf.Conflicts -join ', ')). Preserving state for manual resolution."
                $overallErrors++
                continue
            }
        }

        # Push unpushed verified commits cleanly (never force-push)
        $stPush = Get-WorkspaceGitState -Name $name -Path $ws -ExpectedBranch $branch
        if ($stPush.UnpushedCommits -gt 0 -or (-not $stPush.HasRemoteBranch -and $stPush.AheadMain -gt 0)) {
            $pushRes = Invoke-GitCapture -RepoDir $ws -Args @("push", "-u", "origin", $branch)
            if ($pushRes.ExitCode -ne 0) {
                Write-SyncLog -Level "ERROR" -Message "[$name] Push to origin/$branch failed: $($pushRes.Output)"
                $overallErrors++
                continue
            }
            $headSha = (Invoke-GitCapture -RepoDir $ws -Args @("rev-parse", "--short", "HEAD")).Output
            Write-SyncLog -Level "PUSH" -Message "[$name] Pushed $headSha cleanly to origin/$branch."
        } else {
            Write-SyncLog -Level "OK" -Message "[$name] Already synchronized with origin/$branch @ $($stPush.HeadSha)."
        }
    }

    Write-SyncLog -Level "INFO" -Message "=== Scheduled ULTRON Git Sync Completed (Errors=$overallErrors) ==="
} finally {
    if ($lockStream -ne $null) {
        try { $lockStream.Close() } catch {}
        try { Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue } catch {}
    }
}

if ($overallErrors -gt 0) {
    exit 1
}
exit 0
