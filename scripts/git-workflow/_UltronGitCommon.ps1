# Shared non-destructive Git, locking, snapshot & session helpers for ULTRON multi-agent automation (Windows PowerShell 5.1)
$script:ExpectedRemoteUrl = "https://github.com/DevarapalliCharan359/ULTRON.git"
$script:BackupBaseDir = Join-Path $env:USERPROFILE ".ultron\backups"
$script:DefaultSessionsDir = Join-Path $env:USERPROFILE ".ultron\sessions"
$script:DefaultLogDir = Join-Path $env:USERPROFILE ".ultron\logs"
$script:DefaultLocksDir = Join-Path $env:USERPROFILE ".ultron\locks"
$script:SessionSchemaVersion = 1

function Get-UltronPaths {
    $gitWorkflowDir = Split-Path -Parent $PSCommandPath
    $scriptsDir = Split-Path -Parent $gitWorkflowDir
    $repoRoot = Split-Path -Parent $scriptsDir
    $parentDir = Split-Path -Parent $repoRoot
    $parentLeaf = Split-Path -Leaf $parentDir

    if ($parentLeaf -ieq "workspaces") {
        $ultronBase = Split-Path -Parent $parentDir
        $mainDir = Join-Path $ultronBase "main"
        $workspacesDir = $parentDir
    } else {
        $mainDir = $repoRoot
        $ultronBase = $parentDir
        $workspacesDir = Join-Path $ultronBase "workspaces"
    }

    return [pscustomobject]@{
        BaseDir        = $ultronBase
        MainDir        = $mainDir
        WorkspacesDir  = $workspacesDir
        AntigravityDir = (Join-Path $workspacesDir "ultron-antigravity")
        CodexDir       = (Join-Path $workspacesDir "ultron-codex")
        BackupDir      = $script:BackupBaseDir
        SessionsDir    = $script:DefaultSessionsDir
        LogDir         = $script:DefaultLogDir
        LocksDir       = $script:DefaultLocksDir
        ExpectedRemote = $script:ExpectedRemoteUrl
    }
}

function Get-NormalizedFullPath {
    param([string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path)) { return "" }
    try {
        return ([System.IO.Path]::GetFullPath(($Path -replace "/", "\"))).TrimEnd("\")
    } catch {
        return ($Path -replace "/", "\").TrimEnd("\")
    }
}

function Resolve-UltronWorkspaceSpec {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet("Antigravity", "Codex")]
        [string]$Workspace,
        [string]$WorkspacePath = "",
        [string]$ExpectedRemote = ""
    )
    $paths = Get-UltronPaths
    $remote = if ([string]::IsNullOrWhiteSpace($ExpectedRemote)) { $paths.ExpectedRemote } else { $ExpectedRemote }
    if ($Workspace -eq "Antigravity") {
        $resolvedPath = if ([string]::IsNullOrWhiteSpace($WorkspacePath)) { $paths.AntigravityDir } else { $WorkspacePath }
        return [pscustomobject]@{
            Key            = "antigravity"
            Label          = "Antigravity"
            Branch         = "feature/llm-improvements"
            Path           = $resolvedPath
            ExpectedRemote = $remote
        }
    }
    $resolvedPath = if ([string]::IsNullOrWhiteSpace($WorkspacePath)) { $paths.CodexDir } else { $WorkspacePath }
    return [pscustomobject]@{
        Key            = "codex"
        Label          = "Codex"
        Branch         = "feature/voice-ui"
        Path           = $resolvedPath
        ExpectedRemote = $remote
    }
}

function Protect-UltronLogText {
    param([string]$Text)
    if ([string]::IsNullOrEmpty($Text)) { return "" }
    $out = $Text
    $maskRules = @(
        @{ Pattern = "gsk_[A-Za-z0-9]{16,}"; Repl = "[REDACTED_GROQ_KEY]" },
        @{ Pattern = "AIza[0-9A-Za-z\-_]{25,}"; Repl = "[REDACTED_GOOGLE_KEY]" },
        @{ Pattern = "sk-ant-[A-Za-z0-9\-_]{16,}"; Repl = "[REDACTED_ANTHROPIC_KEY]" },
        @{ Pattern = "sk-[A-Za-z0-9\-_]{20,}"; Repl = "[REDACTED_API_KEY]" },
        @{ Pattern = "hf_[A-Za-z0-9]{16,}"; Repl = "[REDACTED_HF_TOKEN]" },
        @{ Pattern = "ghp_[A-Za-z0-9]{20,}"; Repl = "[REDACTED_GITHUB_TOKEN]" },
        @{ Pattern = "github_pat_[A-Za-z0-9_]{20,}"; Repl = "[REDACTED_GITHUB_PAT]" },
        @{ Pattern = "AKIA[0-9A-Z]{16}"; Repl = "[REDACTED_AWS_KEY]" },
        @{ Pattern = "xox[baprs]-[A-Za-z0-9\-]{10,}"; Repl = "[REDACTED_SLACK_TOKEN]" },
        @{ Pattern = "ya29\.[A-Za-z0-9_\-]{20,}"; Repl = "[REDACTED_OAUTH_TOKEN]" },
        @{ Pattern = "-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"; Repl = "[REDACTED_PRIVATE_KEY]" }
    )
    foreach ($r in $maskRules) {
        $out = [regex]::Replace($out, $r.Pattern, $r.Repl)
    }
    return $out
}

function Test-UltronExcludedPath {
    param([string]$RelPath)
    $norm = ($RelPath -replace "\\", "/") -replace '^\./', ''
    # Explicitly allow placeholder template files while excluding real .env files
    if ($norm -match "(^|/)\.env\.example$") {
        return $false
    }
    if ($norm -match "(^|/)\.venv/|(^|/)__pycache__/|\.py[cod]$|(^|/)\.env($|\.)|\.(?:key|pem|pfx|p12|tmp|bak|db|sqlite|sqlite3)$|(^|/)(?:dist|build|outputs)/") {
        return $true
    }
    if ($norm -match "\.log$" -and $norm -notmatch "CODEX_ACTIVITY_LOG\.txt") {
        return $true
    }
    return $false
}

function Get-UltronSecretPatterns {
    return @(
        @{ Label = "google_api_key"; Pattern = "AIza[0-9A-Za-z\-_]{30,}" },
        @{ Label = "groq_api_key"; Pattern = "gsk_[A-Za-z0-9]{20,}" },
        @{ Label = "anthropic_api_key"; Pattern = "sk-ant-[A-Za-z0-9\-_]{20,}" },
        @{ Label = "openai_style_key"; Pattern = "sk-[A-Za-z0-9\-_]{24,}" },
        @{ Label = "huggingface_token"; Pattern = "hf_[A-Za-z0-9]{20,}" },
        @{ Label = "github_token"; Pattern = "ghp_[A-Za-z0-9]{25,}" },
        @{ Label = "github_pat"; Pattern = "github_pat_[A-Za-z0-9_]{30,}" },
        @{ Label = "aws_access_key"; Pattern = "AKIA[0-9A-Z]{16}" },
        @{ Label = "slack_token"; Pattern = "xox[baprs]-[A-Za-z0-9\-]{10,}" },
        @{ Label = "google_oauth_token"; Pattern = "ya29\.[A-Za-z0-9_\-]{20,}" },
        @{ Label = "private_key_block"; Pattern = "-----BEGIN [A-Z ]*PRIVATE KEY-----" },
        @{ Label = "assigned_secret"; Pattern = "(?i)(?:api_key|app_password|secret_key|password)\s*=\s*[`"'][^`"'\s]{6,}[`"']" }
    )
}

function ConvertTo-WindowsArgString {
    param([string[]]$Arguments)
    $parts = New-Object System.Collections.Generic.List[string]
    foreach ($arg in $Arguments) {
        if ($null -eq $arg) { $arg = "" }
        if ($arg.Length -gt 0 -and $arg -notmatch '[\s"]') {
            $parts.Add($arg)
            continue
        }
        # CommandLineToArgvW-compatible quoting (escapes backslashes before quotes and trailing backslashes)
        $sb = New-Object System.Text.StringBuilder
        [void]$sb.Append('"')
        $bsCount = 0
        foreach ($ch in $arg.ToCharArray()) {
            if ($ch -eq '\') {
                $bsCount++
            } elseif ($ch -eq '"') {
                [void]$sb.Append(('\' * ($bsCount * 2 + 1)) + '"')
                $bsCount = 0
            } else {
                if ($bsCount -gt 0) {
                    [void]$sb.Append('\' * $bsCount)
                    $bsCount = 0
                }
                [void]$sb.Append($ch)
            }
        }
        if ($bsCount -gt 0) {
            [void]$sb.Append('\' * ($bsCount * 2))
        }
        [void]$sb.Append('"')
        $parts.Add($sb.ToString())
    }
    return ($parts -join ' ')
}

function Invoke-GitRaw {
    param(
        [Parameter(Mandatory = $true)][string]$RepoDir,
        [Parameter(Mandatory = $true)][string[]]$Args,
        [int]$TimeoutMs = 120000
    )
    $fullArgs = @("-c", "core.quotepath=false", "-C", $RepoDir) + $Args
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "git"
    $psi.Arguments = ConvertTo-WindowsArgString -Arguments $fullArgs
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $psi.StandardErrorEncoding = [System.Text.UTF8Encoding]::new($false)

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    $started = $false
    try {
        $started = $proc.Start()
        if (-not $started) {
            return [pscustomobject]@{ ExitCode = -1; StdOut = ""; StdErr = "Failed to start git process."; TimedOut = $false }
        }
        $outTask = $proc.StandardOutput.ReadToEndAsync()
        $errTask = $proc.StandardError.ReadToEndAsync()
        $finished = $proc.WaitForExit($TimeoutMs)
        if (-not $finished) {
            try { $proc.Kill() } catch {}
            return [pscustomobject]@{ ExitCode = -1; StdOut = ""; StdErr = "git command timed out after ${TimeoutMs}ms."; TimedOut = $true }
        }
        $proc.WaitForExit()
        $stdout = $outTask.GetAwaiter().GetResult()
        $stderr = $errTask.GetAwaiter().GetResult()
        return [pscustomobject]@{
            ExitCode = $proc.ExitCode
            StdOut   = $stdout
            StdErr   = $stderr
            TimedOut = $false
        }
    } finally {
        if ($proc -ne $null) { $proc.Dispose() }
    }
}

function Invoke-GitCapture {
    param(
        [Parameter(Mandatory = $true)][string]$RepoDir,
        [Parameter(Mandatory = $true)][string[]]$Args,
        [int]$TimeoutMs = 120000
    )
    $raw = Invoke-GitRaw -RepoDir $RepoDir -Args $Args -TimeoutMs $TimeoutMs
    $lines = @($raw.StdOut -split "\r?\n" | Where-Object { $_ -ne "" })
    $combined = (($raw.StdOut, $raw.StdErr) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) -join "`n"
    return [pscustomobject]@{
        ExitCode = $raw.ExitCode
        Output   = $combined.Trim()
        StdOut   = $raw.StdOut
        StdErr   = $raw.StdErr
        Lines    = $lines
        TimedOut = $raw.TimedOut
    }
}

# ==============================================================================
# Persistent Exclusive File-Lock Abstraction (NEVER deletes lock files)
# Lock hierarchy (deadlock-free):
#   Outer: global_git_sync.lock (shared by scheduler, launchers, SYNC_* scripts)
#   Inner: <workspace>.session.lock (antigravity before codex if both ever needed)
# ==============================================================================

function Get-UltronLocksDir {
    param([string]$LocksDir = "")
    $dir = if ([string]::IsNullOrWhiteSpace($LocksDir)) { $script:DefaultLocksDir } else { $LocksDir }
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    return $dir
}

function Get-UltronGlobalGitLockPath {
    param([string]$LocksDir = "")
    return (Join-Path (Get-UltronLocksDir -LocksDir $LocksDir) "global_git_sync.lock")
}

function Invoke-WithUltronFileLock {
    param(
        [Parameter(Mandatory = $true)][string]$LockPath,
        [Parameter(Mandatory = $true)][string]$Label,
        [int]$TimeoutMs = 5000,
        [switch]$NonBlocking,
        [string]$Operation = "",
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )
    $parent = Split-Path -Parent $LockPath
    if (-not [string]::IsNullOrWhiteSpace($parent) -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }

    $effectiveTimeout = if ($NonBlocking) { 0 } else { [Math]::Max(0, $TimeoutMs) }
    $deadline = (Get-Date).AddMilliseconds($effectiveTimeout)
    $stream = $null
    $lastErr = ""

    while ($null -eq $stream) {
        try {
            # Exclusive OS handle IS the sole lock ownership proof; lock file stays persistent on disk.
            $stream = [System.IO.File]::Open($LockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
        } catch {
            $lastErr = $_.Exception.Message
            if ($NonBlocking -or (Get-Date) -ge $deadline) {
                $diag = ""
                try {
                    # Read diagnostic text only if shared reading is ever allowed; never treat PID as lock ownership.
                    $info = Get-Item -LiteralPath $LockPath -ErrorAction SilentlyContinue
                    if ($info) { $diag = " (persistent lock file last write: $($info.LastWriteTimeUtc.ToString('o')))" }
                } catch {}
                $safeErr = Protect-UltronLogText -Text $lastErr
                $ex = New-Object System.TimeoutException "[$Label] Could not acquire exclusive lock '$LockPath'$diag. Contention detail: $safeErr"
                $ex.Data["UltronLockContention"] = $true
                throw $ex
            }
            Start-Sleep -Milliseconds 60
        }
    }

    try {
        try {
            $meta = "PID=$PID Started=$(Get-Date -Format o) Label=$Label Op=$Operation"
            $bytes = [System.Text.Encoding]::UTF8.GetBytes($meta)
            $stream.Position = 0
            $stream.SetLength(0)
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush()
        } catch {
            # Diagnostic metadata write must never disrupt lock safety.
        }
        return (& $Action)
    } finally {
        if ($null -ne $stream) {
            try { $stream.Flush() } catch {}
            try { $stream.Dispose() } catch {}
        }
        # Deliberately DO NOT delete $LockPath: persistent inode prevents unlink/recreate double-lock races.
    }
}

function Invoke-WithGlobalGitLock {
    param(
        [string]$LocksDir = "",
        [int]$TimeoutMs = 15000,
        [switch]$NonBlocking,
        [string]$Operation = "git_op",
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )
    $lockPath = Get-UltronGlobalGitLockPath -LocksDir $LocksDir
    return (Invoke-WithUltronFileLock -LockPath $lockPath -Label "GlobalGitLock" -TimeoutMs $TimeoutMs -NonBlocking:$NonBlocking -Operation $Operation -Action $Action)
}

function Invoke-WithSessionLock {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("Antigravity", "Codex")][string]$Workspace,
        [string]$SessionsDir = "",
        [int]$TimeoutMs = 5000,
        [string]$Operation = "session_op",
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )
    $dir = Get-UltronSessionsDir -SessionsDir $SessionsDir
    $lockPath = Join-Path $dir "$($Workspace.ToLowerInvariant()).session.lock"
    return (Invoke-WithUltronFileLock -LockPath $lockPath -Label "$Workspace-SessionLock" -TimeoutMs $TimeoutMs -Operation $Operation -Action $Action)
}

# ==============================================================================
# NUL-Delimited Snapshot, Index & Dirty Digest Helpers
# ==============================================================================

function Get-Sha256HexString {
    param([string]$Text)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Text)
        $hash = $sha.ComputeHash($bytes)
        return ([System.BitConverter]::ToString($hash) -replace "-", "").ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Get-FileSha256Safe {
    param([string]$FullPath)
    if ([string]::IsNullOrWhiteSpace($FullPath)) { return @{ State = "MISSING"; Hash = "MISSING" } }
    if (Test-Path -LiteralPath $FullPath -PathType Container) { return @{ State = "DIRECTORY"; Hash = "DIRECTORY" } }
    if (-not (Test-Path -LiteralPath $FullPath -PathType Leaf)) { return @{ State = "DELETED"; Hash = "DELETED" } }
    try {
        $fh = (Get-FileHash -LiteralPath $FullPath -Algorithm SHA256).Hash.ToLowerInvariant()
        return @{ State = "FILE"; Hash = $fh }
    } catch {
        return @{ State = "UNREADABLE"; Hash = "UNREADABLE" }
    }
}

function Get-GitIndexEntryMap {
    param([Parameter(Mandatory = $true)][string]$WorkspacePath)
    $map = [ordered]@{}
    $res = Invoke-GitRaw -RepoDir $WorkspacePath -Args @("ls-files", "-s", "-z")
    if ($res.ExitCode -ne 0) {
        throw "git ls-files -s -z failed in '$WorkspacePath': $(Protect-UltronLogText $res.StdErr)"
    }
    $records = $res.StdOut.Split([char]0)
    foreach ($rec in $records) {
        if ([string]::IsNullOrEmpty($rec)) { continue }
        $tab = $rec.IndexOf([char]9)
        if ($tab -lt 0) { continue }
        $meta = $rec.Substring(0, $tab).Trim() -split "\s+"
        $path = $rec.Substring($tab + 1)
        if ($meta.Count -ge 3) {
            $entry = [pscustomobject]@{
                Mode    = $meta[0]
                BlobSha = $meta[1].ToLowerInvariant()
                Stage   = $meta[2]
                Path    = $path
            }
            $key = "$path|$($meta[2])"
            $map[$key] = $entry
        }
    }
    return $map
}

function Get-GitStagedStatusMap {
    param([Parameter(Mandatory = $true)][string]$WorkspacePath)
    $items = New-Object System.Collections.Generic.List[object]
    $res = Invoke-GitRaw -RepoDir $WorkspacePath -Args @("diff", "--cached", "--name-status", "-z", "-M")
    if ($res.ExitCode -ne 0) {
        throw "git diff --cached --name-status -z failed in '$WorkspacePath': $(Protect-UltronLogText $res.StdErr)"
    }
    $tokens = $res.StdOut.Split([char]0)
    $i = 0
    while ($i -lt $tokens.Length) {
        $st = $tokens[$i]
        $i++
        if ([string]::IsNullOrEmpty($st)) { continue }
        if ($st.StartsWith("R") -or $st.StartsWith("C")) {
            $oldPath = if ($i -lt $tokens.Length) { $tokens[$i] } else { "" }; $i++
            $newPath = if ($i -lt $tokens.Length) { $tokens[$i] } else { "" }; $i++
            $items.Add([pscustomobject]@{ Status = $st; RelPath = $newPath; OldPath = $oldPath })
        } else {
            $p = if ($i -lt $tokens.Length) { $tokens[$i] } else { "" }; $i++
            $items.Add([pscustomobject]@{ Status = $st; RelPath = $p; OldPath = "" })
        }
    }
    return $items
}

function Get-GitExpectedBlobSha {
    param(
        [Parameter(Mandatory = $true)][string]$WorkspacePath,
        [Parameter(Mandatory = $true)][string]$RelPath
    )
    $full = Join-Path $WorkspacePath ($RelPath -replace "/", "\")
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
        return ""
    }
    $res = Invoke-GitRaw -RepoDir $WorkspacePath -Args @("hash-object", "--path=$RelPath", "--", $full)
    if ($res.ExitCode -ne 0) {
        throw "git hash-object failed for '$RelPath': $(Protect-UltronLogText $res.StdErr)"
    }
    return $res.StdOut.Trim().ToLowerInvariant()
}

function Get-WorkspaceSnapshot {
    param([Parameter(Mandatory = $true)][string]$WorkspacePath)

    $stRes = Invoke-GitRaw -RepoDir $WorkspacePath -Args @("status", "--porcelain=v1", "-z", "-uall")
    if ($stRes.ExitCode -ne 0) {
        throw "git status --porcelain=v1 -z failed in '$WorkspacePath': $(Protect-UltronLogText $stRes.StdErr)"
    }

    $indexMap = Get-GitIndexEntryMap -WorkspacePath $WorkspacePath
    $stagedDiffItems = Get-GitStagedStatusMap -WorkspacePath $WorkspacePath

    $eligible = New-Object System.Collections.Generic.List[object]
    $excluded = New-Object System.Collections.Generic.List[string]
    $excludedStaged = New-Object System.Collections.Generic.List[string]
    $partialStaged = New-Object System.Collections.Generic.List[string]
    $untrackedPaths = New-Object System.Collections.Generic.List[string]
    $unstagedPaths = New-Object System.Collections.Generic.List[string]

    $tokens = $stRes.StdOut.Split([char]0)
    $i = 0
    while ($i -lt $tokens.Length) {
        $rec = $tokens[$i]
        $i++
        if ([string]::IsNullOrEmpty($rec) -or $rec.Length -lt 4) { continue }
        $xy = $rec.Substring(0, 2)
        $path1 = $rec.Substring(3)
        $oldPath = ""
        if ($xy[0] -eq 'R' -or $xy[0] -eq 'C' -or $xy[1] -eq 'R' -or $xy[1] -eq 'C') {
            $oldPath = if ($i -lt $tokens.Length) { $tokens[$i] } else { "" }
            $i++
        }

        $isExcl1 = Test-UltronExcludedPath -RelPath $path1
        $isExcl2 = if ($oldPath) { Test-UltronExcludedPath -RelPath $oldPath } else { $false }
        $isStaged = ($xy[0] -notin @(' ', '?', '!'))
        if ($isExcl1 -or $isExcl2) {
            if (-not $excluded.Contains($path1)) { $excluded.Add($path1) }
            if ($oldPath -and $isExcl2 -and -not $excluded.Contains($oldPath)) { $excluded.Add($oldPath) }
            if ($isStaged) { $excludedStaged.Add($path1) }
            continue
        }

        $isUnstaged = ($xy[1] -notin @(' ', '?'))
        $isUntracked = ($xy -eq '??')
        $isPartial = ($isStaged -and $isUnstaged)
        if ($isPartial) { $partialStaged.Add("$xy $path1") }
        if ($isUntracked) { $untrackedPaths.Add($path1) }
        elseif ($isUnstaged) { $unstagedPaths.Add($path1) }

        $full = Join-Path $WorkspacePath ($path1 -replace "/", "\")
        $wtInfo = Get-FileSha256Safe -FullPath $full

        $idxKey = "$path1|0"
        $idxMode = "ABSENT"
        $idxBlob = "ABSENT"
        if ($indexMap.Contains($idxKey)) {
            $idxMode = $indexMap[$idxKey].Mode
            $idxBlob = $indexMap[$idxKey].BlobSha
        }
        # Capture non-zero conflict stages too if present
        $conflictStages = @()
        foreach ($stNum in @("1", "2", "3")) {
            $ck = "$path1|$stNum"
            if ($indexMap.Contains($ck)) {
                $conflictStages += "$stNum`:$($indexMap[$ck].Mode):$($indexMap[$ck].BlobSha)"
            }
        }

        $eligible.Add([pscustomobject]@{
            Status          = $xy
            RelPath         = $path1
            OldPath         = $oldPath
            FullPath        = $full
            IsStaged        = $isStaged
            IsUnstaged      = $isUnstaged
            IsUntracked     = $isUntracked
            IsPartialStaged = $isPartial
            IndexMode       = $idxMode
            IndexBlobSha    = $idxBlob
            ConflictStages  = ($conflictStages -join ",")
            WorktreeState   = $wtInfo.State
            WorktreeSha256  = $wtInfo.Hash
        })
    }

    # Build canonical staged records strictly from Git's staged diff + index blob/mode map
    $stagedRecords = New-Object System.Collections.Generic.List[string]
    $stagedEligiblePaths = New-Object System.Collections.Generic.List[string]
    foreach ($sd in $stagedDiffItems) {
        $exNew = Test-UltronExcludedPath -RelPath $sd.RelPath
        $exOld = if ($sd.OldPath) { Test-UltronExcludedPath -RelPath $sd.OldPath } else { $false }
        if ($exNew -or $exOld) {
            if (-not $excludedStaged.Contains($sd.RelPath)) { $excludedStaged.Add($sd.RelPath) }
            continue
        }
        $idxKey = "$($sd.RelPath)|0"
        $m = if ($indexMap.Contains($idxKey)) { $indexMap[$idxKey].Mode } else { "ABSENT" }
        $b = if ($indexMap.Contains($idxKey)) { $indexMap[$idxKey].BlobSha } else { "ABSENT" }
        $stagedEligiblePaths.Add($sd.RelPath)
        $stagedRecords.Add("STAGED|$($sd.Status)|$($sd.RelPath)|$($sd.OldPath)|$m|$b")
    }

    $sortedEligible = @($eligible | Sort-Object { "$($_.RelPath)`0$($_.OldPath)`0$($_.Status)" })
    $snapLines = New-Object System.Collections.Generic.List[string]
    foreach ($e in $sortedEligible) {
        $snapLines.Add("ITEM|$($e.Status)|$($e.RelPath)|$($e.OldPath)|$($e.IndexMode)|$($e.IndexBlobSha)|$($e.ConflictStages)|$($e.WorktreeState)|$($e.WorktreeSha256)")
    }

    $sortedStagedLines = @($stagedRecords | Sort-Object)
    foreach ($sl in $sortedStagedLines) {
        $snapLines.Add($sl)
    }

    $ordinalComparer = [System.StringComparer]::Ordinal
    $sortedEligiblePaths = New-Object System.Collections.Generic.List[string]
    foreach ($ep in ($eligible | ForEach-Object { $_.RelPath })) { $sortedEligiblePaths.Add($ep) }
    $sortedEligiblePaths.Sort($ordinalComparer)

    $sortedStagedPaths = New-Object System.Collections.Generic.List[string]
    foreach ($sp in $stagedEligiblePaths) { if (-not $sortedStagedPaths.Contains($sp)) { $sortedStagedPaths.Add($sp) } }
    $sortedStagedPaths.Sort($ordinalComparer)

    $sortedExcluded = New-Object System.Collections.Generic.List[string]
    foreach ($xp in $excluded) { $sortedExcluded.Add($xp) }
    $sortedExcluded.Sort($ordinalComparer)

    $sortedExcludedStaged = New-Object System.Collections.Generic.List[string]
    foreach ($xsp in $excludedStaged) { $sortedExcludedStaged.Add($xsp) }
    $sortedExcludedStaged.Sort($ordinalComparer)

    $snapshotDigest = if ($snapLines.Count -eq 0) { "" } else { Get-Sha256HexString -Text ($snapLines -join "`n") }
    $stagedDigest = if ($sortedStagedLines.Count -eq 0) { "" } else { Get-Sha256HexString -Text ($sortedStagedLines -join "`n") }

    return [pscustomobject]@{
        Eligible            = $sortedEligible
        EligiblePaths       = @($sortedEligiblePaths)
        ExcludedPaths       = @($sortedExcluded)
        ExcludedStagedPaths = @($sortedExcludedStaged)
        StagedPaths         = @($sortedStagedPaths)
        StagedDiffItems     = @($stagedDiffItems)
        UnstagedPaths       = @($unstagedPaths)
        UntrackedPaths      = @($untrackedPaths)
        PartialStaged       = @($partialStaged)
        SnapshotDigest      = $snapshotDigest
        StagedDigest        = $stagedDigest
        IndexMap            = $indexMap
    }
}

# Backwards-compatible thin wrappers over Get-WorkspaceSnapshot
function Get-WorkspaceEligibleChanges {
    param([Parameter(Mandatory = $true)][string]$WorkspacePath)
    $snap = Get-WorkspaceSnapshot -WorkspacePath $WorkspacePath
    return [pscustomobject]@{
        Eligible = $snap.Eligible
        Excluded = $snap.ExcludedPaths
        Snapshot = $snap
    }
}

function Get-WorkspaceDirtyDigest {
    param([Parameter(Mandatory = $true)][string]$WorkspacePath)
    return (Get-WorkspaceSnapshot -WorkspacePath $WorkspacePath).SnapshotDigest
}

function Get-WorkspaceGitState {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ExpectedBranch,
        [string]$ExpectedRemote = ""
    )
    $wantRemote = if ([string]::IsNullOrWhiteSpace($ExpectedRemote)) { $script:ExpectedRemoteUrl } else { $ExpectedRemote }
    $exists = Test-Path -LiteralPath $Path -PathType Container
    if (-not $exists) {
        return [pscustomobject]@{
            Name           = $Name
            Path           = $Path
            ExpectedBranch = $ExpectedBranch
            ExpectedRemote = $wantRemote
            Exists         = $false
            IsGitRepo      = $false
            Error          = "Workspace folder does not exist."
        }
    }

    $top = Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--show-toplevel")
    if ($top.ExitCode -ne 0) {
        return [pscustomobject]@{
            Name           = $Name
            Path           = $Path
            ExpectedBranch = $ExpectedBranch
            ExpectedRemote = $wantRemote
            Exists         = $true
            IsGitRepo      = $false
            Error          = "Directory is not a Git working tree."
        }
    }

    $normExpected = Get-NormalizedFullPath -Path $Path
    $normTop = Get-NormalizedFullPath -Path $top.Output
    $topMatches = ($normExpected -ieq $normTop)

    $gitDirRes = Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--git-dir")
    $gitDir = $gitDirRes.Output
    if (-not [System.IO.Path]::IsPathRooted($gitDir)) {
        $gitDir = [System.IO.Path]::GetFullPath((Join-Path $Path $gitDir))
    }

    $commonDirRes = Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--git-common-dir")
    $gitCommonDir = if ($commonDirRes.ExitCode -eq 0 -and $commonDirRes.Output) { $commonDirRes.Output } else { $gitDir }
    if (-not [System.IO.Path]::IsPathRooted($gitCommonDir)) {
        $gitCommonDir = [System.IO.Path]::GetFullPath((Join-Path $Path $gitCommonDir))
    }

    $remoteUrl = (Invoke-GitCapture -RepoDir $Path -Args @("remote", "get-url", "origin")).Output
    $branch = (Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--abbrev-ref", "HEAD")).Output
    $headSha = (Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--short", "HEAD")).Output
    $headFullSha = (Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "HEAD")).Output
    $headMsg = (Invoke-GitCapture -RepoDir $Path -Args @("log", "-1", "--format=%s", "HEAD")).Output

    $statusRaw = Invoke-GitRaw -RepoDir $Path -Args @("status", "--porcelain=v1", "-z")
    $statusItems = @()
    if ($statusRaw.ExitCode -eq 0 -and -not [string]::IsNullOrEmpty($statusRaw.StdOut)) {
        $toks = $statusRaw.StdOut.Split([char]0)
        $idx = 0
        while ($idx -lt $toks.Length) {
            $e = $toks[$idx]; $idx++
            if ([string]::IsNullOrEmpty($e) -or $e.Length -lt 4) { continue }
            $xy = $e.Substring(0, 2)
            $p1 = $e.Substring(3)
            if ($xy[0] -eq 'R' -or $xy[0] -eq 'C' -or $xy[1] -eq 'R' -or $xy[1] -eq 'C') {
                $oldP = if ($idx -lt $toks.Length) { $toks[$idx] } else { "" }; $idx++
                $statusItems += "$xy $oldP -> $p1"
            } else {
                $statusItems += "$xy $p1"
            }
        }
    }

    $conflictsRaw = Invoke-GitRaw -RepoDir $Path -Args @("diff", "--name-only", "--diff-filter=U", "-z")
    $conflicts = @($conflictsRaw.StdOut.Split([char]0) | Where-Object { -not [string]::IsNullOrEmpty($_) })

    $inMerge = Test-Path -LiteralPath (Join-Path $gitDir "MERGE_HEAD")
    $inRebase = (Test-Path -LiteralPath (Join-Path $gitDir "rebase-merge")) -or (Test-Path -LiteralPath (Join-Path $gitDir "rebase-apply"))
    $inCherry = Test-Path -LiteralPath (Join-Path $gitDir "CHERRY_PICK_HEAD")
    $inRevert = Test-Path -LiteralPath (Join-Path $gitDir "REVERT_HEAD")
    $inBisect = Test-Path -LiteralPath (Join-Path $gitDir "BISECT_LOG")
    $hasSequencer = Test-Path -LiteralPath (Join-Path $gitDir "sequencer")
    $hasIndexLock = Test-Path -LiteralPath (Join-Path $gitDir "index.lock")

    $originMainRef = Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main")
    $behindMain = 0
    $aheadMain = 0
    $originMainSha = ""
    $hasOriginMain = ($originMainRef.ExitCode -eq 0)
    if ($hasOriginMain) {
        $originMainSha = (Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--short", "origin/main")).Output
        $counts = (Invoke-GitCapture -RepoDir $Path -Args @("rev-list", "--left-right", "--count", "HEAD...origin/main")).Output
        if ($counts -match "^(\d+)\s+(\d+)$") {
            $aheadMain = [int]$Matches[1]
            $behindMain = [int]$Matches[2]
        }
    }

    $remoteBranchRef = Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--verify", "--quiet", "refs/remotes/origin/$branch")
    $hasRemoteBranch = ($remoteBranchRef.ExitCode -eq 0)
    $unpushed = 0
    $behindRemote = 0
    if ($hasRemoteBranch) {
        $bCounts = (Invoke-GitCapture -RepoDir $Path -Args @("rev-list", "--left-right", "--count", "HEAD...origin/$branch")).Output
        if ($bCounts -match "^(\d+)\s+(\d+)$") {
            $unpushed = [int]$Matches[1]
            $behindRemote = [int]$Matches[2]
        }
    } else {
        $unpushed = $aheadMain
    }

    $venvPy = Join-Path $Path ".venv\Scripts\python.exe"
    $venvOk = Test-Path -LiteralPath $venvPy -PathType Leaf
    $venvVer = ""
    if ($venvOk) {
        try {
            $venvVer = (& $venvPy -c "import sys; print(sys.executable + ' (' + sys.version.split()[0] + ')')" 2>$null)
        } catch {
            $venvVer = "$venvPy (check failed)"
        }
    }

    $hasActiveOp = ($inMerge -or $inRebase -or $inCherry -or $inRevert -or $inBisect -or $hasSequencer -or ($conflicts.Count -gt 0))

    return [pscustomobject]@{
        Name            = $Name
        Path            = $Path
        TopLevel        = $normTop
        TopLevelValid   = $topMatches
        GitDir          = $gitDir
        GitCommonDir    = $gitCommonDir
        ExpectedBranch  = $ExpectedBranch
        ExpectedRemote  = $wantRemote
        Exists          = $true
        IsGitRepo       = $true
        RemoteUrl       = $remoteUrl
        RemoteValid     = ($remoteUrl -eq $wantRemote)
        Branch          = $branch
        BranchValid     = ($branch -eq $ExpectedBranch)
        HeadSha         = $headSha
        HeadFullSha     = $headFullSha
        HeadSubject     = $headMsg
        HasOriginMain   = $hasOriginMain
        OriginMainSha   = $originMainSha
        AheadMain       = $aheadMain
        BehindMain      = $behindMain
        HasRemoteBranch = $hasRemoteBranch
        UnpushedCommits = $unpushed
        BehindRemote    = $behindRemote
        DirtyFiles      = $statusItems
        DirtyCount      = $statusItems.Count
        Conflicts       = $conflicts
        InMerge         = $inMerge
        InRebase        = $inRebase
        InCherryPick    = $inCherry
        InRevert        = $inRevert
        InBisect        = $inBisect
        HasSequencer    = $hasSequencer
        HasActiveOp     = $hasActiveOp
        HasIndexLock    = $hasIndexLock
        VenvOk          = $venvOk
        VenvPython      = $venvPy
        VenvInfo        = $venvVer
        Error           = ""
    }
}

function Invoke-SafeFetchOrigin {
    param([Parameter(Mandatory = $true)][string]$RepoDir)
    return (Invoke-GitCapture -RepoDir $RepoDir -Args @("fetch", "origin", "--prune"))
}

function Test-RemoteBranchSha {
    param(
        [Parameter(Mandatory = $true)][string]$RepoDir,
        [Parameter(Mandatory = $true)][string]$Branch,
        [Parameter(Mandatory = $true)][string]$ExpectedFullSha
    )
    $res = Invoke-GitCapture -RepoDir $RepoDir -Args @("ls-remote", "--heads", "origin", "refs/heads/$Branch")
    if ($res.ExitCode -ne 0) {
        return [pscustomobject]@{ Verified = $false; RemoteSha = ""; Error = (Protect-UltronLogText $res.Output) }
    }
    $remoteSha = ""
    foreach ($ln in $res.Lines) {
        if ($ln -match "^([0-9a-fA-F]{40})\s+refs/heads/") {
            $remoteSha = $Matches[1].ToLowerInvariant()
            break
        }
    }
    if (-not $remoteSha) {
        return [pscustomobject]@{ Verified = $false; RemoteSha = ""; Error = "Remote ref refs/heads/$Branch not found." }
    }
    return [pscustomobject]@{
        Verified  = ($remoteSha -eq $ExpectedFullSha.ToLowerInvariant())
        RemoteSha = $remoteSha
        Error     = if ($remoteSha -eq $ExpectedFullSha.ToLowerInvariant()) { "" } else { "Remote SHA $remoteSha != local HEAD $ExpectedFullSha" }
    }
}

# ==============================================================================
# Explicit Development-Session Coordination Helpers (strict CAS + zero timeout auto-release)
# ==============================================================================

function Get-UltronSessionsDir {
    param([string]$SessionsDir = "")
    $dir = if ([string]::IsNullOrWhiteSpace($SessionsDir)) { $script:DefaultSessionsDir } else { $SessionsDir }
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    return $dir
}

function Get-UltronSessionFilePath {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("Antigravity", "Codex")][string]$Workspace,
        [string]$SessionsDir = ""
    )
    $dir = Get-UltronSessionsDir -SessionsDir $SessionsDir
    return (Join-Path $dir "$($Workspace.ToLowerInvariant()).session.json")
}

function Write-SessionFileAtomic {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][object]$Data
    )
    $tmp = "$FilePath.tmp.$PID.$([guid]::NewGuid().ToString('N').Substring(0,8))"
    $json = $Data | ConvertTo-Json -Depth 8
    [System.IO.File]::WriteAllText($tmp, $json, [System.Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $tmp -Destination $FilePath -Force
}

function Get-UltronSessionState {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("Antigravity", "Codex")][string]$Workspace,
        [string]$SessionsDir = ""
    )
    $file = Get-UltronSessionFilePath -Workspace $Workspace -SessionsDir $SessionsDir
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        return [pscustomobject]@{
            Exists             = $false
            Valid              = $true
            FilePath           = $file
            Workspace          = $Workspace.ToLowerInvariant()
            State              = "none"
            ReadyForAutoCommit = $false
            Session            = $null
            Error              = ""
        }
    }
    try {
        $raw = [System.IO.File]::ReadAllText($file, [System.Text.Encoding]::UTF8)
        $obj = $raw | ConvertFrom-Json
        $expectedKey = $Workspace.ToLowerInvariant()
        if ($null -eq $obj -or [int]$obj.schema_version -ne $script:SessionSchemaVersion) {
            return [pscustomobject]@{
                Exists             = $true
                Valid              = $false
                FilePath           = $file
                Workspace          = $expectedKey
                State              = "invalid"
                ReadyForAutoCommit = $false
                Session            = $obj
                Error              = "Unsupported or missing session schema_version ('$($obj.schema_version)', expected $script:SessionSchemaVersion)."
            }
        }
        if ($obj.workspace -ne $expectedKey -or $obj.owner -ne $expectedKey) {
            return [pscustomobject]@{
                Exists             = $true
                Valid              = $false
                FilePath           = $file
                Workspace          = $expectedKey
                State              = "invalid"
                ReadyForAutoCommit = $false
                Session            = $obj
                Error              = "Session ownership mismatch (file owner='$($obj.owner)', workspace='$($obj.workspace)', expected='$expectedKey')."
            }
        }
        $st = [string]$obj.state
        if ($st -notin @("active", "completed", "recovered")) {
            return [pscustomobject]@{
                Exists             = $true
                Valid              = $false
                FilePath           = $file
                Workspace          = $expectedKey
                State              = "invalid"
                ReadyForAutoCommit = $false
                Session            = $obj
                Error              = "Unknown session state '$st'."
            }
        }
        if ([string]::IsNullOrWhiteSpace([string]$obj.session_id)) {
            return [pscustomobject]@{
                Exists             = $true
                Valid              = $false
                FilePath           = $file
                Workspace          = $expectedKey
                State              = "invalid"
                ReadyForAutoCommit = $false
                Session            = $obj
                Error              = "Session marker is missing session_id."
            }
        }
        return [pscustomobject]@{
            Exists             = $true
            Valid              = $true
            FilePath           = $file
            Workspace          = $expectedKey
            State              = $st
            ReadyForAutoCommit = [bool]$obj.ready_for_auto_commit
            Session            = $obj
            Error              = ""
        }
    } catch {
        return [pscustomobject]@{
            Exists             = $true
            Valid              = $false
            FilePath           = $file
            Workspace          = $Workspace.ToLowerInvariant()
            State              = "corrupt"
            ReadyForAutoCommit = $false
            Session            = $null
            Error              = "Failed to parse session JSON: $($_.Exception.Message)"
        }
    }
}

function Start-UltronSession {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("Antigravity", "Codex")][string]$Workspace,
        [string]$StartedBy = "manual",
        [switch]$AttachExisting,
        [string]$SessionId = "",
        [string]$SessionsDir = "",
        [string]$WorkspacePath = "",
        [string]$ExpectedRemote = ""
    )
    $spec = Resolve-UltronWorkspaceSpec -Workspace $Workspace -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
    $gitState = Get-WorkspaceGitState -Name $spec.Label -Path $spec.Path -ExpectedBranch $spec.Branch -ExpectedRemote $spec.ExpectedRemote
    if (-not $gitState.IsGitRepo) {
        throw "[$($spec.Label)] Cannot start session — invalid Git workspace '$($spec.Path)': $($gitState.Error)"
    }
    if (-not $gitState.TopLevelValid) {
        throw "[$($spec.Label)] Cannot start session — Git top-level '$($gitState.TopLevel)' does not match workspace path '$($spec.Path)'."
    }
    if (-not $gitState.RemoteValid) {
        throw "[$($spec.Label)] Cannot start session — origin remote '$($gitState.RemoteUrl)' does not match '$($spec.ExpectedRemote)'."
    }
    if (-not $gitState.BranchValid) {
        throw "[$($spec.Label)] Cannot start session — expected branch '$($spec.Branch)', got '$($gitState.Branch)'."
    }
    if (-not $AttachExisting) {
        if ($gitState.HasIndexLock) {
            throw "[$($spec.Label)] Cannot start session while Git index.lock is active at '$($gitState.GitDir)\index.lock'."
        }
        if ($gitState.HasActiveOp) {
            throw "[$($spec.Label)] Cannot start session while merge/rebase/cherry-pick/revert/bisect/conflict is active."
        }
    }

    $normPath = Get-NormalizedFullPath -Path $spec.Path
    return (Invoke-WithSessionLock -Workspace $Workspace -SessionsDir $SessionsDir -Operation "start_session" -Action {
        $cur = Get-UltronSessionState -Workspace $Workspace -SessionsDir $SessionsDir
        if ($cur.Exists -and -not $cur.Valid) {
            throw "[$($spec.Label)] Existing session marker is invalid/corrupt ($($cur.Error)). Run END_ULTRON_SESSION.ps1 -Workspace $Workspace -RecoverAbandoned -Reason '...' to recover safely."
        }
        $nowIso = (Get-Date).ToString("o")
        if ($cur.Exists -and $cur.State -eq "active") {
            if (-not $AttachExisting) {
                throw "[$($spec.Label)] An active session already exists (ID=$($cur.Session.session_id), started=$($cur.Session.started_at), windows=$($cur.Session.window_count)). Pass -AttachExisting to attach another window, or end/recover the session explicitly with END_ULTRON_SESSION.ps1."
            }
            $s = $cur.Session
            if (-not [string]::IsNullOrWhiteSpace($SessionId) -and [string]$s.session_id -ne $SessionId) {
                throw "[$($spec.Label)] Cannot attach — SessionId mismatch (active='$($s.session_id)', requested='$SessionId')."
            }
            if ((Get-NormalizedFullPath -Path ([string]$s.workspace_path)) -ine $normPath) {
                throw "[$($spec.Label)] Cannot attach — workspace path mismatch (session='$($s.workspace_path)', current='$normPath')."
            }
            if ([string]$s.branch -ne $spec.Branch) {
                throw "[$($spec.Label)] Cannot attach — branch mismatch (session='$($s.branch)', expected='$($spec.Branch)')."
            }
            if ([string]$s.git_common_dir -and ((Get-NormalizedFullPath -Path ([string]$s.git_common_dir)) -ine (Get-NormalizedFullPath -Path $gitState.GitCommonDir))) {
                throw "[$($spec.Label)] Cannot attach — repository identity mismatch (git_common_dir)."
            }
            $wc = if ($null -ne $s.window_count) { [int]$s.window_count + 1 } else { 2 }
            $updated = [ordered]@{
                schema_version         = $script:SessionSchemaVersion
                workspace              = $spec.Key
                owner                  = $spec.Key
                branch                 = $spec.Branch
                workspace_path         = $normPath
                git_common_dir         = (Get-NormalizedFullPath -Path $gitState.GitCommonDir)
                expected_remote        = $spec.ExpectedRemote
                state                  = "active"
                ready_for_auto_commit  = $false
                session_id             = [string]$s.session_id
                started_at             = [string]$s.started_at
                started_by             = [string]$s.started_by
                last_attached_at       = $nowIso
                last_attached_by       = $StartedBy
                window_count           = $wc
                completed_at           = $null
                completed_by           = $null
                completion_note        = ""
                completed_head_sha     = ""
                completed_dirty_digest = ""
                completed_staged_digest = ""
                completed_staged_paths = @()
                completed_eligible_paths = @()
                auto_synced_commit     = ""
                auto_synced_at         = $null
                recovered_at           = $null
                recovered_reason       = ""
                recovered_by           = ""
            }
            Write-SessionFileAtomic -FilePath $cur.FilePath -Data $updated
            return [pscustomobject]@{
                Action    = "attached"
                FilePath  = $cur.FilePath
                SessionId = $updated.session_id
                Session   = [pscustomobject]$updated
            }
        }

        if ($AttachExisting -and -not [string]::IsNullOrWhiteSpace($SessionId)) {
            throw "[$($spec.Label)] Cannot attach to SessionId '$SessionId' — no active session exists (current state='$($cur.State)')."
        }

        $prefix = if ($spec.Key -eq "antigravity") { "ag" } else { "cx" }
        $sid = "{0}-{1}-{2}" -f $prefix, (Get-Date -Format "yyyyMMdd-HHmmss"), ([guid]::NewGuid().ToString("N").Substring(0, 8))
        $fresh = [ordered]@{
            schema_version         = $script:SessionSchemaVersion
            workspace              = $spec.Key
            owner                  = $spec.Key
            branch                 = $spec.Branch
            workspace_path         = $normPath
            git_common_dir         = (Get-NormalizedFullPath -Path $gitState.GitCommonDir)
            expected_remote        = $spec.ExpectedRemote
            state                  = "active"
            ready_for_auto_commit  = $false
            session_id             = $sid
            started_at             = $nowIso
            started_by             = $StartedBy
            last_attached_at       = $nowIso
            last_attached_by       = $StartedBy
            window_count           = 1
            completed_at           = $null
            completed_by           = $null
            completion_note        = ""
            completed_head_sha     = ""
            completed_dirty_digest = ""
            completed_staged_digest = ""
            completed_staged_paths = @()
            completed_eligible_paths = @()
            auto_synced_commit     = ""
            auto_synced_at         = $null
            recovered_at           = $null
            recovered_reason       = ""
            recovered_by           = ""
        }
        Write-SessionFileAtomic -FilePath $cur.FilePath -Data $fresh
        return [pscustomobject]@{
            Action    = "started"
            FilePath  = $cur.FilePath
            SessionId = $sid
            Session   = [pscustomobject]$fresh
        }
    })
}

function End-UltronSession {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("Antigravity", "Codex")][string]$Workspace,
        [string]$SessionId = "",
        [string]$CompletedBy = "manual",
        [string]$Note = "",
        [switch]$NoAutoCommit,
        [string]$SessionsDir = "",
        [string]$WorkspacePath = "",
        [string]$ExpectedRemote = ""
    )
    $spec = Resolve-UltronWorkspaceSpec -Workspace $Workspace -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
    $gitState = Get-WorkspaceGitState -Name $spec.Label -Path $spec.Path -ExpectedBranch $spec.Branch -ExpectedRemote $spec.ExpectedRemote
    if (-not $gitState.IsGitRepo -or -not $gitState.TopLevelValid) {
        throw "[$($spec.Label)] Cannot end session — invalid Git workspace '$($spec.Path)': $($gitState.Error)"
    }
    if (-not $gitState.RemoteValid) {
        throw "[$($spec.Label)] Cannot end session — origin remote mismatch."
    }
    if (-not $gitState.BranchValid) {
        throw "[$($spec.Label)] Cannot end session — expected branch '$($spec.Branch)', got '$($gitState.Branch)'."
    }
    if ($gitState.HasActiveOp) {
        throw "[$($spec.Label)] Cannot mark session complete while merge/rebase/cherry-pick/revert/bisect/conflict is active. Resolve manually or use -RecoverAbandoned."
    }
    if ($gitState.HasIndexLock) {
        throw "[$($spec.Label)] Cannot mark session complete while Git index.lock exists. Wait for Git to finish or inspect the lock."
    }

    $normPath = Get-NormalizedFullPath -Path $spec.Path
    return (Invoke-WithSessionLock -Workspace $Workspace -SessionsDir $SessionsDir -Operation "end_session" -Action {
        $cur = Get-UltronSessionState -Workspace $Workspace -SessionsDir $SessionsDir
        if (-not $cur.Exists) {
            throw "[$($spec.Label)] No active session exists to complete at '$($cur.FilePath)'."
        }
        if (-not $cur.Valid) {
            throw "[$($spec.Label)] Session marker is invalid/corrupt ($($cur.Error)). Use -RecoverAbandoned -Reason '...' for manual recovery."
        }
        if ($cur.State -ne "active") {
            throw "[$($spec.Label)] Session is already in state '$($cur.State)' (ID=$($cur.Session.session_id)), not 'active'."
        }
        if (-not [string]::IsNullOrWhiteSpace($SessionId) -and [string]$cur.Session.session_id -ne $SessionId) {
            throw "[$($spec.Label)] SessionId mismatch. Active session is '$($cur.Session.session_id)', got '$SessionId'."
        }
        if ((Get-NormalizedFullPath -Path ([string]$cur.Session.workspace_path)) -ine $normPath) {
            throw "[$($spec.Label)] Workspace path mismatch. Active session belongs to '$($cur.Session.workspace_path)', not '$normPath'."
        }
        if ([string]$cur.Session.branch -ne $spec.Branch) {
            throw "[$($spec.Label)] Branch mismatch. Active session belongs to '$($cur.Session.branch)', not '$($spec.Branch)'."
        }

        $snap = Get-WorkspaceSnapshot -WorkspacePath $spec.Path
        if (-not $NoAutoCommit -and $snap.PartialStaged.Count -gt 0) {
            throw "[$($spec.Label)] Cannot authorize auto-commit with partially staged files ($($snap.PartialStaged -join ', ')). Finish staging/committing manually or pass -NoAutoCommit."
        }
        if (-not $NoAutoCommit -and $snap.ExcludedStagedPaths.Count -gt 0) {
            throw "[$($spec.Label)] Cannot authorize auto-commit while excluded files are staged ($($snap.ExcludedStagedPaths -join ', '))."
        }

        $nowIso = (Get-Date).ToString("o")
        $updated = [ordered]@{
            schema_version           = $script:SessionSchemaVersion
            workspace                = $spec.Key
            owner                    = $spec.Key
            branch                   = $spec.Branch
            workspace_path           = $normPath
            git_common_dir           = (Get-NormalizedFullPath -Path $gitState.GitCommonDir)
            expected_remote          = $spec.ExpectedRemote
            state                    = "completed"
            ready_for_auto_commit    = (-not $NoAutoCommit)
            session_id               = [string]$cur.Session.session_id
            started_at               = [string]$cur.Session.started_at
            started_by               = [string]$cur.Session.started_by
            last_attached_at         = [string]$cur.Session.last_attached_at
            last_attached_by         = [string]$cur.Session.last_attached_by
            window_count             = [int]$cur.Session.window_count
            completed_at             = $nowIso
            completed_by             = $CompletedBy
            completion_note          = $Note
            completed_head_sha       = $gitState.HeadFullSha
            completed_dirty_digest   = $snap.SnapshotDigest
            completed_staged_digest  = $snap.StagedDigest
            completed_staged_paths   = @($snap.StagedPaths)
            completed_eligible_paths = @($snap.EligiblePaths)
            auto_synced_commit       = ""
            auto_synced_at           = $null
            recovered_at             = $null
            recovered_reason         = ""
            recovered_by             = ""
        }
        Write-SessionFileAtomic -FilePath $cur.FilePath -Data $updated
        return [pscustomobject]@{
            Action    = "completed"
            FilePath  = $cur.FilePath
            SessionId = $updated.session_id
            Snapshot  = $snap
            Session   = [pscustomobject]$updated
        }
    })
}

function Recover-UltronSession {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("Antigravity", "Codex")][string]$Workspace,
        [Parameter(Mandatory = $true)][string]$Reason,
        [string]$RecoveredBy = "manual-recovery",
        [string]$SessionsDir = "",
        [string]$WorkspacePath = "",
        [string]$ExpectedRemote = ""
    )
    if ([string]::IsNullOrWhiteSpace($Reason)) {
        throw "[$Workspace] Manual recovery requires a non-empty -Reason."
    }
    $spec = Resolve-UltronWorkspaceSpec -Workspace $Workspace -WorkspacePath $WorkspacePath -ExpectedRemote $ExpectedRemote
    $normPath = Get-NormalizedFullPath -Path $spec.Path
    return (Invoke-WithSessionLock -Workspace $Workspace -SessionsDir $SessionsDir -Operation "recover_session" -Action {
        $dir = Get-UltronSessionsDir -SessionsDir $SessionsDir
        $file = Get-UltronSessionFilePath -Workspace $Workspace -SessionsDir $SessionsDir
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
            throw "[$($spec.Label)] No session marker found to recover at '$file'."
        }

        # Archive with guaranteed-unique filename (never overwrites existing archive record)
        $archDir = Join-Path $dir "archive"
        if (-not (Test-Path -LiteralPath $archDir)) {
            New-Item -ItemType Directory -Path $archDir -Force | Out-Null
        }
        $stamp = Get-Date -Format "yyyyMMdd_HHmmss_fff"
        $uniq = [guid]::NewGuid().ToString("N").Substring(0, 8)
        $archPath = Join-Path $archDir "$($spec.Key)_recovered_${stamp}_${uniq}.json"
        if (Test-Path -LiteralPath $archPath) {
            throw "[$($spec.Label)] Archive collision detected at '$archPath'; refusing to overwrite."
        }
        Copy-Item -LiteralPath $file -Destination $archPath -ErrorAction Stop

        $prevId = "unknown"
        $prevStarted = ""
        try {
            $oldObj = [System.IO.File]::ReadAllText($file, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
            if ($oldObj.session_id) { $prevId = [string]$oldObj.session_id }
            if ($oldObj.started_at) { $prevStarted = [string]$oldObj.started_at }
        } catch {}

        $nowIso = (Get-Date).ToString("o")
        # Recovered sessions are NEVER authorized for automatic commit or push.
        $rec = [ordered]@{
            schema_version           = $script:SessionSchemaVersion
            workspace                = $spec.Key
            owner                    = $spec.Key
            branch                   = $spec.Branch
            workspace_path           = $normPath
            git_common_dir           = ""
            expected_remote          = $spec.ExpectedRemote
            state                    = "recovered"
            ready_for_auto_commit    = $false
            session_id               = $prevId
            started_at               = $prevStarted
            started_by               = "recovered"
            last_attached_at         = $nowIso
            last_attached_by         = $RecoveredBy
            window_count             = 0
            completed_at             = $null
            completed_by             = $null
            completion_note          = ""
            completed_head_sha       = ""
            completed_dirty_digest   = ""
            completed_staged_digest  = ""
            completed_staged_paths   = @()
            completed_eligible_paths = @()
            auto_synced_commit       = ""
            auto_synced_at           = $null
            recovered_at             = $nowIso
            recovered_reason         = $Reason
            recovered_by             = $RecoveredBy
            archived_from            = $archPath
        }
        Write-SessionFileAtomic -FilePath $file -Data $rec
        return [pscustomobject]@{
            Action      = "recovered"
            FilePath    = $file
            ArchivePath = $archPath
            SessionId   = $prevId
            Session     = [pscustomobject]$rec
        }
    })
}

function Update-UltronSessionCommittedHead {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("Antigravity", "Codex")][string]$Workspace,
        [Parameter(Mandatory = $true)][string]$ExpectedSessionId,
        [Parameter(Mandatory = $true)][string]$ExpectedPreviousHeadSha,
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$ExpectedCompletionDigest,
        [Parameter(Mandatory = $true)][string]$ExpectedBranch,
        [Parameter(Mandatory = $true)][string]$ExpectedWorkspacePath,
        [Parameter(Mandatory = $true)][string]$NewHeadFullSha,
        [string]$SessionsDir = ""
    )
    $normExpected = Get-NormalizedFullPath -Path $ExpectedWorkspacePath
    return (Invoke-WithSessionLock -Workspace $Workspace -SessionsDir $SessionsDir -Operation "cas_commit_head" -Action {
        $cur = Get-UltronSessionState -Workspace $Workspace -SessionsDir $SessionsDir
        if (-not $cur.Exists -or -not $cur.Valid) {
            return [pscustomobject]@{ Ok = $false; Error = "Session marker missing or invalid: $($cur.Error)" }
        }
        $s = $cur.Session
        if ($cur.State -ne "completed" -or -not [bool]$s.ready_for_auto_commit) {
            return [pscustomobject]@{ Ok = $false; Error = "Session state='$($cur.State)', ready=$($s.ready_for_auto_commit) (expected completed + ready=true)." }
        }
        if ([string]$s.session_id -ne $ExpectedSessionId) {
            return [pscustomobject]@{ Ok = $false; Error = "SessionId mismatch (actual='$($s.session_id)', expected='$ExpectedSessionId')." }
        }
        if ([string]$s.completed_head_sha -ne $ExpectedPreviousHeadSha) {
            return [pscustomobject]@{ Ok = $false; Error = "Previous HEAD mismatch (actual='$($s.completed_head_sha)', expected='$ExpectedPreviousHeadSha')." }
        }
        if ([string]$s.completed_dirty_digest -ne $ExpectedCompletionDigest) {
            return [pscustomobject]@{ Ok = $false; Error = "Completion digest mismatch." }
        }
        if ([string]$s.branch -ne $ExpectedBranch) {
            return [pscustomobject]@{ Ok = $false; Error = "Branch mismatch (actual='$($s.branch)', expected='$ExpectedBranch')." }
        }
        if ((Get-NormalizedFullPath -Path ([string]$s.workspace_path)) -ine $normExpected) {
            return [pscustomobject]@{ Ok = $false; Error = "Workspace path mismatch (actual='$($s.workspace_path)', expected='$normExpected')." }
        }

        $updated = [ordered]@{
            schema_version           = $script:SessionSchemaVersion
            workspace                = [string]$s.workspace
            owner                    = [string]$s.owner
            branch                   = [string]$s.branch
            workspace_path           = [string]$s.workspace_path
            git_common_dir           = [string]$s.git_common_dir
            expected_remote          = [string]$s.expected_remote
            state                    = "completed"
            ready_for_auto_commit    = $true
            session_id               = [string]$s.session_id
            started_at               = [string]$s.started_at
            started_by               = [string]$s.started_by
            last_attached_at         = [string]$s.last_attached_at
            last_attached_by         = [string]$s.last_attached_by
            window_count             = [int]$s.window_count
            completed_at             = [string]$s.completed_at
            completed_by             = [string]$s.completed_by
            completion_note          = [string]$s.completion_note
            completed_head_sha       = $NewHeadFullSha
            previous_completed_head  = $ExpectedPreviousHeadSha
            completed_dirty_digest   = ""
            completed_staged_digest  = ""
            completed_staged_paths   = @()
            completed_eligible_paths = @()
            auto_synced_commit       = ""
            auto_synced_at           = $null
            recovered_at             = $null
            recovered_reason         = ""
            recovered_by             = ""
        }
        Write-SessionFileAtomic -FilePath $cur.FilePath -Data $updated
        return [pscustomobject]@{ Ok = $true; Error = ""; Session = [pscustomobject]$updated }
    })
}

function Complete-UltronSessionAutoSync {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("Antigravity", "Codex")][string]$Workspace,
        [Parameter(Mandatory = $true)][string]$ExpectedSessionId,
        [Parameter(Mandatory = $true)][string]$ExpectedAuthorizedCommitSha,
        [Parameter(Mandatory = $true)][string]$ExpectedBranch,
        [Parameter(Mandatory = $true)][string]$ExpectedWorkspacePath,
        [string]$SessionsDir = ""
    )
    $normExpected = Get-NormalizedFullPath -Path $ExpectedWorkspacePath
    return (Invoke-WithSessionLock -Workspace $Workspace -SessionsDir $SessionsDir -Operation "cas_complete_sync" -Action {
        $cur = Get-UltronSessionState -Workspace $Workspace -SessionsDir $SessionsDir
        if (-not $cur.Exists -or -not $cur.Valid) {
            return [pscustomobject]@{ Ok = $false; Error = "Session marker missing or invalid: $($cur.Error)" }
        }
        $s = $cur.Session
        if ($cur.State -ne "completed") {
            return [pscustomobject]@{ Ok = $false; Error = "Session state='$($cur.State)' (expected 'completed')." }
        }
        if ([string]$s.session_id -ne $ExpectedSessionId) {
            return [pscustomobject]@{ Ok = $false; Error = "SessionId mismatch (actual='$($s.session_id)', expected='$ExpectedSessionId')." }
        }
        if ([string]$s.completed_head_sha -ne $ExpectedAuthorizedCommitSha) {
            return [pscustomobject]@{ Ok = $false; Error = "Authorized commit SHA mismatch (actual='$($s.completed_head_sha)', expected='$ExpectedAuthorizedCommitSha')." }
        }
        if ([string]$s.branch -ne $ExpectedBranch) {
            return [pscustomobject]@{ Ok = $false; Error = "Branch mismatch (actual='$($s.branch)', expected='$ExpectedBranch')." }
        }
        if ((Get-NormalizedFullPath -Path ([string]$s.workspace_path)) -ine $normExpected) {
            return [pscustomobject]@{ Ok = $false; Error = "Workspace path mismatch (actual='$($s.workspace_path)', expected='$normExpected')." }
        }

        $updated = [ordered]@{
            schema_version           = $script:SessionSchemaVersion
            workspace                = [string]$s.workspace
            owner                    = [string]$s.owner
            branch                   = [string]$s.branch
            workspace_path           = [string]$s.workspace_path
            git_common_dir           = [string]$s.git_common_dir
            expected_remote          = [string]$s.expected_remote
            state                    = "completed"
            ready_for_auto_commit    = $false
            session_id               = [string]$s.session_id
            started_at               = [string]$s.started_at
            started_by               = [string]$s.started_by
            last_attached_at         = [string]$s.last_attached_at
            last_attached_by         = [string]$s.last_attached_by
            window_count             = [int]$s.window_count
            completed_at             = [string]$s.completed_at
            completed_by             = [string]$s.completed_by
            completion_note          = [string]$s.completion_note
            completed_head_sha       = [string]$s.completed_head_sha
            completed_dirty_digest   = [string]$s.completed_dirty_digest
            completed_staged_digest  = [string]$s.completed_staged_digest
            completed_staged_paths   = @($s.completed_staged_paths)
            completed_eligible_paths = @($s.completed_eligible_paths)
            auto_synced_commit       = $ExpectedAuthorizedCommitSha
            auto_synced_at           = (Get-Date).ToString("o")
            recovered_at             = $null
            recovered_reason         = ""
            recovered_by             = ""
        }
        Write-SessionFileAtomic -FilePath $cur.FilePath -Data $updated
        return [pscustomobject]@{ Ok = $true; Error = ""; Session = [pscustomobject]$updated }
    })
}

# ==============================================================================
# Lock-Coordinated, Session-Safe Pre-Session Workspace Sync
# ==============================================================================

function Sync-FeatureWorkspace {
    param(
        [Parameter(Mandatory = $true)][string]$AgentLabel,
        [Parameter(Mandatory = $true)][string]$WorkspacePath,
        [Parameter(Mandatory = $true)][string]$ExpectedBranch,
        [ValidateSet("", "Antigravity", "Codex")][string]$WorkspaceKey = "",
        [string]$SessionsDir = "",
        [string]$LocksDir = "",
        [string]$ExpectedRemote = "",
        [switch]$NoFetch,
        [switch]$DryRun,
        [switch]$AlreadyHoldingGlobalLock
    )

    $effectiveWsKey = $WorkspaceKey
    if ([string]::IsNullOrWhiteSpace($effectiveWsKey)) {
        if ($AgentLabel -in @("Antigravity", "Codex")) { $effectiveWsKey = $AgentLabel }
    }

    $body = {
        # 1. Check session state BEFORE modifying or fetching for this workspace
        if (-not [string]::IsNullOrWhiteSpace($effectiveWsKey)) {
            $sess = Get-UltronSessionState -Workspace $effectiveWsKey -SessionsDir $SessionsDir
            if ($sess.Exists -and -not $sess.Valid) {
                throw "[$AgentLabel] Refusing sync — session marker is invalid/corrupt ($($sess.Error)). Recover manually first."
            }
            if ($sess.Exists -and $sess.State -eq "active") {
                throw "[$AgentLabel] Refusing sync — active development session (ID=$($sess.Session.session_id)) is open. Never modify branch/tree under an active session."
            }
            if ($sess.Exists -and $sess.State -eq "completed" -and $sess.ReadyForAutoCommit) {
                throw "[$AgentLabel] Refusing sync — completed session (ID=$($sess.Session.session_id)) has pending auto-commit/push authorization. Complete sync or clear authorization first."
            }
        }

        $state = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch -ExpectedRemote $ExpectedRemote
        if (-not $state.IsGitRepo) {
            throw "[$AgentLabel] Invalid workspace at '$WorkspacePath': $($state.Error)"
        }
        if (-not $state.TopLevelValid) {
            throw "[$AgentLabel] Git top-level '$($state.TopLevel)' does not match workspace '$WorkspacePath'."
        }
        if (-not $state.RemoteValid) {
            throw "[$AgentLabel] Origin remote mismatch. Expected '$($state.ExpectedRemote)', got '$($state.RemoteUrl)'."
        }
        if ($state.HasIndexLock) {
            throw "[$AgentLabel] Git index.lock is active at '$($state.GitDir)\index.lock'. Wait for active Git operation to finish or inspect safely."
        }
        if ($state.HasActiveOp) {
            throw "[$AgentLabel] Active merge/rebase/cherry-pick/revert/bisect/conflict detected in '$WorkspacePath'. Resolve manually before syncing."
        }
        if (-not $state.BranchValid) {
            throw "[$AgentLabel] Workspace is on '$($state.Branch)' instead of expected '$ExpectedBranch'."
        }
        if ($state.DirtyCount -gt 0) {
            Write-Warning "[$AgentLabel] Uncommitted changes detected ($($state.DirtyCount) item(s)):"
            $state.DirtyFiles | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
            throw "[$AgentLabel] Stopping sync to protect local uncommitted work. Review, commit, or back up changes before syncing."
        }

        if ($DryRun) {
            Write-Host "[DryRun] [$AgentLabel] Read-only sync check passed at $($state.Branch) @ $($state.HeadSha) (behind remote=$($state.BehindRemote), behind main=$($state.BehindMain)). No fetch/merge executed." -ForegroundColor DarkGray
            return $state
        }

        if (-not $NoFetch) {
            Write-Host "[$AgentLabel] Fetching latest GitHub changes from origin..." -ForegroundColor Cyan
            $fetchRes = Invoke-SafeFetchOrigin -RepoDir $WorkspacePath
            if ($fetchRes.ExitCode -ne 0) {
                throw "[$AgentLabel] git fetch origin failed: $(Protect-UltronLogText $fetchRes.Output)"
            }
        }

        $state = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch -ExpectedRemote $ExpectedRemote
        if ($state.HasIndexLock -or $state.HasActiveOp) {
            throw "[$AgentLabel] Git state changed during fetch (lock or active operation detected). Aborting sync safely."
        }
        if ($state.HasRemoteBranch -and $state.BehindRemote -gt 0) {
            if ($state.UnpushedCommits -eq 0) {
                Write-Host "[$AgentLabel] Fast-forwarding '$ExpectedBranch' with origin/$ExpectedBranch ($($state.BehindRemote) commit(s))..." -ForegroundColor Cyan
                $ff = Invoke-GitCapture -RepoDir $WorkspacePath -Args @("merge", "--ff-only", "origin/$ExpectedBranch")
                if ($ff.ExitCode -ne 0) {
                    throw "[$AgentLabel] Could not fast-forward origin/$ExpectedBranch cleanly: $($ff.Output)"
                }
            } else {
                throw "[$AgentLabel] Branch '$ExpectedBranch' has diverged ($($state.UnpushedCommits) local commit(s), $($state.BehindRemote) behind origin/$ExpectedBranch). Reconcile manually before merging origin/main."
            }
        }

        $state = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch -ExpectedRemote $ExpectedRemote
        if ($state.HasOriginMain -and $state.BehindMain -gt 0) {
            Write-Host "[$AgentLabel] Merging latest approved origin/main ($($state.OriginMainSha)) into '$ExpectedBranch' ($($state.BehindMain) commit(s) behind)..." -ForegroundColor Cyan
            $mg = Invoke-GitCapture -RepoDir $WorkspacePath -Args @("merge", "--no-edit", "origin/main")
            if ($mg.ExitCode -ne 0) {
                $post = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch -ExpectedRemote $ExpectedRemote
                if ($post.Conflicts.Count -gt 0) {
                    Write-Warning "[$AgentLabel] Merge paused on conflicts so no work is overwritten. Conflicting file(s):"
                    $post.Conflicts | ForEach-Object { Write-Host "  CONFLICT: $_" -ForegroundColor Red }
                    throw "[$AgentLabel] Resolve conflicts carefully in '$WorkspacePath', run tests, and commit merge."
                }
                throw "[$AgentLabel] Sync merge halted: $($mg.Output)"
            }
            Write-Host "[$AgentLabel] Synchronized cleanly with origin/main ($($state.OriginMainSha))." -ForegroundColor Green
        } elseif ($state.HasOriginMain) {
            Write-Host "[$AgentLabel] Already up to date with approved origin/main ($($state.OriginMainSha))." -ForegroundColor Green
        } else {
            Write-Warning "[$AgentLabel] Remote ref origin/main not found; skipped main integration."
        }

        $final = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch -ExpectedRemote $ExpectedRemote
        if (-not $final.IsGitRepo -or -not $final.RemoteValid -or -not $final.BranchValid) {
            throw "[$AgentLabel] Final Git state verification failed after sync (Branch=$($final.Branch), RemoteValid=$($final.RemoteValid))."
        }
        if ($final.HasIndexLock -or $final.HasActiveOp) {
            throw "[$AgentLabel] Final Git state verification detected an active lock or merge/rebase/conflict."
        }
        if ($final.DirtyCount -gt 0) {
            throw "[$AgentLabel] Final Git state verification expected a clean working tree but found $($final.DirtyCount) dirty item(s)."
        }
        Write-Host "[$AgentLabel] Verified ready at $($final.Branch) @ $($final.HeadSha) (ahead of main: $($final.AheadMain), unpushed: $($final.UnpushedCommits))." -ForegroundColor Green
        return $final
    }

    if ($DryRun -or $AlreadyHoldingGlobalLock) {
        return (& $body)
    }
    return (Invoke-WithGlobalGitLock -LocksDir $LocksDir -Operation "sync_$AgentLabel" -Action $body)
}
