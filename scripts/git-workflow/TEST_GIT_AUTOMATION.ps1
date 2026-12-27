<#
.SYNOPSIS
    Comprehensive isolated regression & multi-laptop safety test suite for ULTRON Git automation.
.DESCRIPTION
    Runs exclusively inside temporary directories with local bare remotes — NEVER commits, pushes, or modifies
    the real ULTRON repositories, GitHub remote, live sessions, or ULTRON-AutoGitSync scheduled task.
#>
param(
    [switch]$IncludeRealDryRun
)

$ErrorActionPreference = 'Stop'
$wfDir = $PSScriptRoot
$commonPath = Join-Path $wfDir "_UltronGitCommon.ps1"
. $commonPath

# Find an existing Python interpreter for isolated test-runner assertions (never writes into real .venv)
$pathsReal = Get-UltronPaths
$realPy = Join-Path $pathsReal.AntigravityDir ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $realPy)) {
    $cmdPy = Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmdPy) { $realPy = $cmdPy.Source }
}

$results = New-Object System.Collections.Generic.List[object]
function Add-Result {
    param([string]$Id, [string]$Group, [string]$Name, [bool]$Pass, [string]$Detail)
    $results.Add([pscustomobject]@{ Id = $Id; Group = $Group; Name = $Name; Pass = $Pass; Detail = $Detail })
    $tag = if ($Pass) { "PASS" } else { "FAIL" }
    $color = if ($Pass) { "Green" } else { "Red" }
    Write-Host ("[{0}] {1,-6} [{2}] {3} :: {4}" -f $tag, $Id, $Group, $Name, $Detail) -ForegroundColor $color
}

$sandbox = Join-Path ([System.IO.Path]::GetTempPath()) ("ultron_git_reg_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Path $sandbox -Force | Out-Null

function Invoke-PlainGit {
    param([string]$Dir, [string[]]$GitArgs)
    $r = Invoke-GitRaw -RepoDir $Dir -Args $GitArgs
    if ($r.ExitCode -ne 0) {
        throw "git $($GitArgs -join ' ') failed in '$Dir': $($r.StdErr) $($r.StdOut)"
    }
    return $r.StdOut.Trim()
}

function New-IsolatedCluster {
    param([string]$Label, [switch]$WithPython)
    $dir = Join-Path $sandbox $Label
    $bare = Join-Path $dir "origin.git"
    $main = Join-Path $dir "main"
    $ag = Join-Path $dir "workspaces\ultron-antigravity"
    $cx = Join-Path $dir "workspaces\ultron-codex"
    $sess = Join-Path $dir "sessions"
    $locks = Join-Path $dir "locks"
    $log = Join-Path $dir "logs\git_sync.log"
    New-Item -ItemType Directory -Path "$dir\workspaces", $sess, $locks, "$dir\logs" -Force | Out-Null

    $null = Invoke-GitRaw -RepoDir $dir -Args @("init", "--bare", "-b", "main", $bare)
    $null = Invoke-GitRaw -RepoDir $dir -Args @("clone", $bare, $main)
    $null = Invoke-PlainGit $main @("config", "user.name", "ULTRON Test")
    $null = Invoke-PlainGit $main @("config", "user.email", "test@example.local")
    $null = Invoke-PlainGit $main @("config", "core.autocrlf", "true")

    New-Item -ItemType Directory -Path "$main\ultron", "$main\tests" -Force | Out-Null
    [System.IO.File]::WriteAllText("$main\.gitignore", ".venv/`n__pycache__/`n*.py[cod]`n.env`n")
    [System.IO.File]::WriteAllText("$main\README.md", "base line`n")
    [System.IO.File]::WriteAllText("$main\ultron\__init__.py", "")
    [System.IO.File]::WriteAllText("$main\tests\__init__.py", "")
    [System.IO.File]::WriteAllText("$main\tests\test_animation_system.py", "import unittest`nclass T(unittest.TestCase):`n    def test_ok(self): self.assertTrue(True)`n")
    [System.IO.File]::WriteAllText("$main\tests\test_ultron.py", @"
import unittest
class TestSafety(unittest.TestCase):
    def test_ok(self): self.assertTrue(True)
class TestAudioAndVoice(unittest.TestCase):
    def test_ok(self): self.assertTrue(True)
class TestLowLatencyHumanConversation(unittest.TestCase):
    def test_ok(self): self.assertTrue(True)
class TestNextGenIntelligenceAndPerformance(unittest.TestCase):
    def test_ok(self): self.assertTrue(True)
class TestPersistentMemorySystem(unittest.TestCase):
    def test_ok(self): self.assertTrue(True)
class TestCognitiveSafetyAndDatasets(unittest.TestCase):
    def test_ok(self): self.assertTrue(True)
"@)
    $null = Invoke-PlainGit $main @("add", "-A")
    $null = Invoke-PlainGit $main @("commit", "-m", "initial")
    $null = Invoke-PlainGit $main @("push", "-u", "origin", "main")
    $null = Invoke-PlainGit $main @("branch", "feature/llm-improvements")
    $null = Invoke-PlainGit $main @("branch", "feature/voice-ui")
    $null = Invoke-PlainGit $main @("push", "-u", "origin", "feature/llm-improvements", "feature/voice-ui")
    $null = Invoke-PlainGit $main @("worktree", "add", $ag, "feature/llm-improvements")
    $null = Invoke-PlainGit $main @("worktree", "add", $cx, "feature/voice-ui")

    foreach ($w in @($main, $ag, $cx)) {
        $null = Invoke-PlainGit $w @("config", "user.name", "ULTRON Test")
        $null = Invoke-PlainGit $w @("config", "user.email", "test@example.local")
        if ($WithPython -and (Test-Path -LiteralPath $realPy)) {
            $vDir = Join-Path $w ".venv\Scripts"
            New-Item -ItemType Directory -Path $vDir -Force | Out-Null
            Copy-Item -LiteralPath $realPy -Destination (Join-Path $vDir "python.exe") -Force
            $srcCfg = Join-Path (Split-Path -Parent (Split-Path -Parent $realPy)) "pyvenv.cfg"
            if (Test-Path -LiteralPath $srcCfg) {
                Copy-Item -LiteralPath $srcCfg -Destination (Join-Path $w ".venv\pyvenv.cfg") -Force
            }
        }
    }
    return [pscustomobject]@{ Dir = $dir; Bare = $bare; Main = $main; Ag = $ag; Cx = $cx; Sess = $sess; Locks = $locks; Log = $log }
}

function Invoke-AutoSyncSandbox {
    param($C, [switch]$DryRun, [switch]$FetchOnly, [int]$SettleSeconds = 0, [int]$TestTimeoutSeconds = 60, [string]$OverrideRemote = "")
    $rem = if ($OverrideRemote) { $OverrideRemote } else { $C.Bare }
    $p = @{
        MainDir            = $C.Main
        AntigravityDir     = $C.Ag
        CodexDir           = $C.Cx
        SessionsDir        = $C.Sess
        LocksDir           = $C.Locks
        LogPath            = $C.Log
        ExpectedRemote     = $rem
        SettleSeconds      = $SettleSeconds
        TestTimeoutSeconds = $TestTimeoutSeconds
    }
    if ($DryRun) { $p.DryRun = $true }
    if ($FetchOnly) { $p.FetchOnly = $true }
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $null = & (Join-Path $wfDir "AUTO_SYNC_ULTRON.ps1") @p 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    $logTxt = if (Test-Path -LiteralPath $C.Log) { [System.IO.File]::ReadAllText($C.Log) } else { "" }
    return [pscustomobject]@{ ExitCode = $code; Log = $logTxt }
}

function Get-RepoFingerprint {
    param([string]$RepoDir)
    $head = (Invoke-GitRaw -RepoDir $RepoDir -Args @("rev-parse", "HEAD")).StdOut.Trim()
    $refs = (Invoke-GitRaw -RepoDir $RepoDir -Args @("show-ref")).StdOut.Trim()
    $gd = (Invoke-GitRaw -RepoDir $RepoDir -Args @("rev-parse", "--git-dir")).StdOut.Trim()
    if (-not [System.IO.Path]::IsPathRooted($gd)) { $gd = Join-Path $RepoDir $gd }
    $fhPath = Join-Path $gd "FETCH_HEAD"
    $fh = if (Test-Path $fhPath) { (Get-FileHash $fhPath -Algorithm SHA256).Hash } else { "NONE" }
    $idxPath = Join-Path $gd "index"
    $idx = if (Test-Path $idxPath) { (Get-FileHash $idxPath -Algorithm SHA256).Hash } else { "NONE" }
    $snap = (Get-WorkspaceSnapshot -WorkspacePath $RepoDir).SnapshotDigest
    return "HEAD=$head|REFS=$refs|FH=$fh|IDX=$idx|SNAP=$snap"
}

try {
    # ---------------- SYNTAX ----------------
    $psFiles = @(Get-ChildItem -LiteralPath $wfDir -Filter "*.ps1")
    $errs = @()
    foreach ($f in $psFiles) {
        $t = $null; $e = $null
        $null = [System.Management.Automation.Language.Parser]::ParseFile($f.FullName, [ref]$t, [ref]$e)
        if ($e -and $e.Count -gt 0) { $errs += "$($f.Name): $($e[0].Message)" }
    }
    Add-Result "S01" "Syntax" "All workflow scripts parse in PS 5.1" ($errs.Count -eq 0) $(if ($errs.Count -eq 0) { "$($psFiles.Count)/$($psFiles.Count) clean" } else { $errs -join "; " })

    # ---------------- LOCKING ----------------
    $lockDir = Join-Path $sandbox "lock_tests"
    New-Item -ItemType Directory -Path $lockDir -Force | Out-Null
    $lkFile = Join-Path $lockDir "test.lock"
    $holderScript = @'
param([string]$LockPath, [string]$ReadyPath, [int]$HoldMs = 2500)
$s = [System.IO.File]::Open($LockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
try {
    [System.IO.File]::WriteAllText($ReadyPath, "HELD")
    Start-Sleep -Milliseconds $HoldMs
} finally {
    $s.Dispose()
}
'@
    $holderPath = Join-Path $lockDir "holder.ps1"
    [System.IO.File]::WriteAllText($holderPath, $holderScript, [System.Text.UTF8Encoding]::new($false))
    $ready1 = Join-Path $lockDir "ready1.flag"
    $hArg = "-NoProfile -File `"$holderPath`" -LockPath `"$lkFile`" -ReadyPath `"$ready1`" -HoldMs 2200"
    $proc = Start-Process -FilePath "powershell.exe" -ArgumentList $hArg -PassThru -WindowStyle Hidden
    $waitUntil = (Get-Date).AddSeconds(6)
    while (-not (Test-Path -LiteralPath $ready1) -and (Get-Date) -lt $waitUntil) { Start-Sleep -Milliseconds 50 }
    $contended = $false
    try {
        $null = Invoke-WithUltronFileLock -LockPath $lkFile -Label "TestLock" -TimeoutMs 250 -Action { "should not run" }
    } catch {
        $contended = ($_.Exception.Data.Contains("UltronLockContention"))
    }
    $proc.WaitForExit(8000) | Out-Null
    $persisted = Test-Path -LiteralPath $lkFile
    $reacquired = (Invoke-WithUltronFileLock -LockPath $lkFile -Label "TestLock" -TimeoutMs 1500 -Action { $true })
    Add-Result "L01" "Locking" "Competing process blocked; persistent lock file allows clean re-acquire" ($contended -and $persisted -and $reacquired) "contended=$contended, persisted=$persisted, reacquired=$reacquired"

    $excThrown = $false
    try { Invoke-WithUltronFileLock -LockPath $lkFile -Label "ExcTest" -TimeoutMs 500 -Action { throw "boom" } } catch { $excThrown = $true }
    $afterExc = (Invoke-WithUltronFileLock -LockPath $lkFile -Label "ExcTest" -TimeoutMs 500 -Action { "ok" }) -eq "ok"
    Add-Result "L02" "Locking" "Lock handle released after exception without deleting lock file" ($excThrown -and $afterExc -and (Test-Path $lkFile)) "exc=$excThrown, reacquired=$afterExc"

    $orderOk = Invoke-WithGlobalGitLock -LocksDir $lockDir -TimeoutMs 1000 -Action {
        Invoke-WithSessionLock -Workspace Antigravity -SessionsDir $lockDir -TimeoutMs 1000 -Action {
            Invoke-WithSessionLock -Workspace Codex -SessionsDir $lockDir -TimeoutMs 1000 -Action { $true }
        }
    }
    Add-Result "L03" "Locking" "Consistent outer->inner lock order succeeds deadlock-free" $orderOk "global->ag->codex=$orderOk"

    $cLock = New-IsolatedCluster "l04_global_contention"
    $gHolder = Join-Path $cLock.Locks "global_git_sync.lock"
    $ready2 = Join-Path $lockDir "ready2.flag"
    $hArg2 = "-NoProfile -File `"$holderPath`" -LockPath `"$gHolder`" -ReadyPath `"$ready2`" -HoldMs 3000"
    $p3 = Start-Process -FilePath "powershell.exe" -ArgumentList $hArg2 -PassThru -WindowStyle Hidden
    $waitUntil2 = (Get-Date).AddSeconds(6)
    while (-not (Test-Path -LiteralPath $ready2) -and (Get-Date) -lt $waitUntil2) { Start-Sleep -Milliseconds 50 }
    $syncContended = $false
    try {
        $null = Invoke-WithGlobalGitLock -LocksDir $cLock.Locks -TimeoutMs 250 -Action { "should not run" }
    } catch {
        $syncContended = ($_.Exception.Data.Contains("UltronLockContention"))
    }
    $rLock = Invoke-AutoSyncSandbox -C $cLock
    $p3.WaitForExit(8000) | Out-Null
    Add-Result "L04" "Locking" "Scheduler & Sync share global lock and skip safely on contention" ($syncContended -and $rLock.Log -match "GLOBAL_LOCK_ACTIVE" -and $rLock.ExitCode -eq 0) "syncContended=$syncContended, exit=$($rLock.ExitCode), logged=$($rLock.Log -match 'GLOBAL_LOCK_ACTIVE')"

    # ---------------- SESSIONS ----------------
    $cS = New-IsolatedCluster "s_cluster"
    $sStart = Start-UltronSession -Workspace Antigravity -SessionsDir $cS.Sess -WorkspacePath $cS.Ag -ExpectedRemote $cS.Bare
    $badBranch = $false
    try { $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cS.Sess -WorkspacePath $cS.Cx -ExpectedRemote $cS.Bare } catch { $badBranch = $true }
    $badPath = $false
    try { $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cS.Sess -WorkspacePath (Join-Path $sandbox "missing_dir") -ExpectedRemote $cS.Bare } catch { $badPath = $true }
    $activeSyncBlocked = $false
    try { $null = Sync-FeatureWorkspace -AgentLabel "Antigravity" -WorkspaceKey "Antigravity" -WorkspacePath $cS.Ag -ExpectedBranch "feature/llm-improvements" -SessionsDir $cS.Sess -LocksDir $cS.Locks -ExpectedRemote $cS.Bare } catch { $activeSyncBlocked = ($_.Exception.Message -match "active development session") }
    $badAttach = $false
    try { $null = Start-UltronSession -Workspace Antigravity -AttachExisting -SessionId "wrong-id" -SessionsDir $cS.Sess -WorkspacePath $cS.Ag -ExpectedRemote $cS.Bare } catch { $badAttach = $true }
    $goodAttach = Start-UltronSession -Workspace Antigravity -AttachExisting -SessionId $sStart.SessionId -SessionsDir $cS.Sess -WorkspacePath $cS.Ag -ExpectedRemote $cS.Bare
    Add-Result "SS1" "Sessions" "Creation, invalid branch/path rejection, active-session sync block, attach validation" ($sStart.Action -eq "started" -and $badBranch -and $badPath -and $activeSyncBlocked -and $badAttach -and $goodAttach.Session.window_count -eq 2) "badBr=$badBranch, badPath=$badPath, syncBlk=$activeSyncBlocked, badAtt=$badAttach, wc=$($goodAttach.Session.window_count)"

    $crossEnd = $false
    try { $null = End-UltronSession -Workspace Codex -SessionId $sStart.SessionId -SessionsDir $cS.Sess -WorkspacePath $cS.Cx -ExpectedRemote $cS.Bare } catch { $crossEnd = $true }
    $badIdEnd = $false
    try { $null = End-UltronSession -Workspace Antigravity -SessionId "ag-wrong" -SessionsDir $cS.Sess -WorkspacePath $cS.Ag -ExpectedRemote $cS.Bare } catch { $badIdEnd = $true }
    $rec1 = Recover-UltronSession -Workspace Antigravity -Reason "crash 1" -SessionsDir $cS.Sess -WorkspacePath $cS.Ag -ExpectedRemote $cS.Bare
    $rec2 = Recover-UltronSession -Workspace Antigravity -Reason "crash 2" -SessionsDir $cS.Sess -WorkspacePath $cS.Ag -ExpectedRemote $cS.Bare
    $uniqArch = ($rec1.ArchivePath -ne $rec2.ArchivePath) -and (Test-Path $rec1.ArchivePath) -and (Test-Path $rec2.ArchivePath) -and (-not $rec2.Session.ready_for_auto_commit)
    # Corrupt marker check
    [System.IO.File]::WriteAllText((Get-UltronSessionFilePath -Workspace Codex -SessionsDir $cS.Sess), "{bad json", [System.Text.UTF8Encoding]::new($false))
    $corrupt = Get-UltronSessionState -Workspace Codex -SessionsDir $cS.Sess
    # Wrong schema version check
    [System.IO.File]::WriteAllText((Get-UltronSessionFilePath -Workspace Codex -SessionsDir $cS.Sess), '{"schema_version":99,"workspace":"codex","owner":"codex","state":"active","session_id":"x"}', [System.Text.UTF8Encoding]::new($false))
    $badSchema = Get-UltronSessionState -Workspace Codex -SessionsDir $cS.Sess
    Add-Result "SS2" "Sessions" "Cross-workspace/ID rejection, unique non-overwrite recovery archives, corrupt & schema checks" ($crossEnd -and $badIdEnd -and $uniqArch -and (-not $corrupt.Valid) -and (-not $badSchema.Valid)) "cross=$crossEnd, badId=$badIdEnd, uniqArch=$uniqArch, corrupt=$(-not $corrupt.Valid), badSchema=$(-not $badSchema.Valid)"

    # CAS checks on Update-UltronSessionCommittedHead & Complete-UltronSessionAutoSync (with real dirty snapshot + clean test)
    $s2 = Start-UltronSession -Workspace Antigravity -SessionsDir $cS.Sess -WorkspacePath $cS.Ag -ExpectedRemote $cS.Bare
    [System.IO.File]::WriteAllText((Join-Path $cS.Ag "cas_change.txt"), "cas")
    $h0 = Invoke-PlainGit $cS.Ag @("rev-parse", "HEAD")
    $e2 = End-UltronSession -Workspace Antigravity -SessionId $s2.SessionId -SessionsDir $cS.Sess -WorkspacePath $cS.Ag -ExpectedRemote $cS.Bare
    $casBad1 = Update-UltronSessionCommittedHead -Workspace Antigravity -ExpectedSessionId $s2.SessionId -ExpectedPreviousHeadSha "0000000000000000000000000000000000000000" -ExpectedCompletionDigest $e2.Session.completed_dirty_digest -ExpectedBranch "feature/llm-improvements" -ExpectedWorkspacePath $cS.Ag -NewHeadFullSha "1111111111111111111111111111111111111111" -SessionsDir $cS.Sess
    $casBad2 = Update-UltronSessionCommittedHead -Workspace Antigravity -ExpectedSessionId $s2.SessionId -ExpectedPreviousHeadSha $h0 -ExpectedCompletionDigest "baddigest" -ExpectedBranch "feature/llm-improvements" -ExpectedWorkspacePath $cS.Ag -NewHeadFullSha "1111111111111111111111111111111111111111" -SessionsDir $cS.Sess
    $casBad3 = Update-UltronSessionCommittedHead -Workspace Antigravity -ExpectedSessionId $s2.SessionId -ExpectedPreviousHeadSha $h0 -ExpectedCompletionDigest $e2.Session.completed_dirty_digest -ExpectedBranch "wrong-branch" -ExpectedWorkspacePath $cS.Ag -NewHeadFullSha "1111111111111111111111111111111111111111" -SessionsDir $cS.Sess
    $casOk1 = Update-UltronSessionCommittedHead -Workspace Antigravity -ExpectedSessionId $s2.SessionId -ExpectedPreviousHeadSha $h0 -ExpectedCompletionDigest $e2.Session.completed_dirty_digest -ExpectedBranch "feature/llm-improvements" -ExpectedWorkspacePath $cS.Ag -NewHeadFullSha "1111111111111111111111111111111111111111" -SessionsDir $cS.Sess
    $syncBad = Complete-UltronSessionAutoSync -Workspace Antigravity -ExpectedSessionId $s2.SessionId -ExpectedAuthorizedCommitSha "2222222222222222222222222222222222222222" -ExpectedBranch "feature/llm-improvements" -ExpectedWorkspacePath $cS.Ag -SessionsDir $cS.Sess
    $syncOk = Complete-UltronSessionAutoSync -Workspace Antigravity -ExpectedSessionId $s2.SessionId -ExpectedAuthorizedCommitSha "1111111111111111111111111111111111111111" -ExpectedBranch "feature/llm-improvements" -ExpectedWorkspacePath $cS.Ag -SessionsDir $cS.Sess
    Add-Result "SS3" "Sessions" "CAS checks reject mismatched HEAD/digest/branch/SHA and succeed when exact" ((-not $casBad1.Ok) -and (-not $casBad2.Ok) -and (-not $casBad3.Ok) -and $casOk1.Ok -and (-not $syncBad.Ok) -and $syncOk.Ok -and (-not $syncOk.Session.ready_for_auto_commit)) "badH=$(-not $casBad1.Ok), badD=$(-not $casBad2.Ok), badBr=$(-not $casBad3.Ok), ok1=$($casOk1.Ok), sBad=$(-not $syncBad.Ok), sOk=$($syncOk.Ok)"

    # ---------------- SNAPSHOTS ----------------
    $cSn = New-IsolatedCluster "sn_cluster"
    $dClean = (Get-WorkspaceSnapshot -WorkspacePath $cSn.Ag).SnapshotDigest
    # Unicode + spaces + single-quote + binary + untracked
    $uFile = Join-Path $cSn.Ag "café 日本語 'test'.txt"
    [System.IO.File]::WriteAllText($uFile, "hello", [System.Text.UTF8Encoding]::new($false))
    $bFile = Join-Path $cSn.Ag "blob.bin"
    [System.IO.File]::WriteAllBytes($bFile, [byte[]](0, 1, 2, 127, 255))
    $sn1 = Get-WorkspaceSnapshot -WorkspacePath $cSn.Ag
    $sn1b = Get-WorkspaceSnapshot -WorkspacePath $cSn.Ag
    # Excluded .env ignored from eligible
    [System.IO.File]::WriteAllText((Join-Path $cSn.Ag ".env"), "SECRET_KEY=dummyvalue12345")
    $snEnv = Get-WorkspaceSnapshot -WorkspacePath $cSn.Ag
    # Index-only modification (stage v2 into index, restore README.md worktree back to v1!)
    $origReadme = [System.IO.File]::ReadAllText((Join-Path $cSn.Ag "README.md"))
    [System.IO.File]::WriteAllText((Join-Path $cSn.Ag "README.md"), "staged only v2`n")
    $null = Invoke-PlainGit $cSn.Ag @("add", "README.md")
    [System.IO.File]::WriteAllText((Join-Path $cSn.Ag "README.md"), $origReadme)
    $snIdx = Get-WorkspaceSnapshot -WorkspacePath $cSn.Ag
    # Rename + Deletion + Partial staging detection
    $null = Invoke-PlainGit $cSn.Ag @("mv", "ultron/__init__.py", "ultron/renamed init.py")
    $snRen = Get-WorkspaceSnapshot -WorkspacePath $cSn.Ag
    Add-Result "SN1" "Snapshot" "Deterministic NUL snapshot handles Unicode/spaces/quotes/binary/excluded/index-only/rename/partial" (
        $dClean -eq "" -and
        $sn1.SnapshotDigest -eq $sn1b.SnapshotDigest -and
        $sn1.EligiblePaths -contains "café 日本語 'test'.txt" -and
        $sn1.EligiblePaths -contains "blob.bin" -and
        $snEnv.SnapshotDigest -eq $sn1.SnapshotDigest -and
        $snIdx.SnapshotDigest -ne $snEnv.SnapshotDigest -and
        $snIdx.PartialStaged.Count -gt 0 -and
        $snRen.StagedPaths -contains "ultron/renamed init.py"
    ) "det=$($sn1.SnapshotDigest -eq $sn1b.SnapshotDigest), idxDiff=$($snIdx.SnapshotDigest -ne $snEnv.SnapshotDigest), partial=$($snIdx.PartialStaged.Count), ren=$($snRen.StagedPaths -contains 'ultron/renamed init.py')"

    # ---------------- DRYRUN IMMUTABILITY ----------------
    $cDry = New-IsolatedCluster "dry_cluster" -WithPython
    [System.IO.File]::WriteAllText((Join-Path $cDry.Main "README.md"), "remote ahead`n")
    $null = Invoke-PlainGit $cDry.Main @("commit", "-am", "remote ahead")
    $null = Invoke-PlainGit $cDry.Main @("push", "origin", "main")
    # Update bare feature branch from a separate push? No — main moved ahead, Ag hasn't fetched!
    $fpBeforeAg = Get-RepoFingerprint -RepoDir $cDry.Ag
    $fpBeforeMain = Get-RepoFingerprint -RepoDir $cDry.Main
    $locksBefore = @(Get-ChildItem -LiteralPath $cDry.Locks -Force -ErrorAction SilentlyContinue).Count
    $rDry = Invoke-AutoSyncSandbox -C $cDry -DryRun
    $null = & (Join-Path $wfDir "OPEN_ANTIGRAVITY_WORKSPACE.ps1") -WorkspacePath $cDry.Ag -SessionsDir $cDry.Sess -LocksDir $cDry.Locks -ExpectedRemote $cDry.Bare -DryRun 2>&1
    $null = & (Join-Path $wfDir "OPEN_CODEX_WORKSPACE.ps1") -WorkspacePath $cDry.Cx -SessionsDir $cDry.Sess -LocksDir $cDry.Locks -ExpectedRemote $cDry.Bare -DryRun 2>&1
    $fpAfterAg = Get-RepoFingerprint -RepoDir $cDry.Ag
    $fpAfterMain = Get-RepoFingerprint -RepoDir $cDry.Main
    $locksAfter = @(Get-ChildItem -LiteralPath $cDry.Locks -Force -ErrorAction SilentlyContinue).Count
    $sessCount = @(Get-ChildItem -LiteralPath $cDry.Sess -File -ErrorAction SilentlyContinue).Count
    Add-Result "DR1" "DryRun" "AUTO_SYNC & launchers -DryRun make zero fetch/ref/index/lock/session/tree mutations" (
        $rDry.ExitCode -eq 0 -and
        $fpBeforeAg -eq $fpAfterAg -and
        $fpBeforeMain -eq $fpAfterMain -and
        $locksBefore -eq $locksAfter -and
        $sessCount -eq 0 -and
        $rDry.Log -match "SKIPPED_DRYRUN"
    ) "agSame=$($fpBeforeAg -eq $fpAfterAg), mainSame=$($fpBeforeMain -eq $fpAfterMain), locks=$locksAfter, sess=$sessCount"

    # ---------------- COMMIT & PUSH PIPELINE ----------------
    $cCp = New-IsolatedCluster "cp_cluster" -WithPython
    $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cCp.Sess -WorkspacePath $cCp.Ag -ExpectedRemote $cCp.Bare
    [System.IO.File]::WriteAllText((Join-Path $cCp.Ag "feature.py"), "VALUE = 42`n")
    $null = End-UltronSession -Workspace Antigravity -Note "ok" -SessionsDir $cCp.Sess -WorkspacePath $cCp.Ag -ExpectedRemote $cCp.Bare
    $rCp = Invoke-AutoSyncSandbox -C $cCp
    $agH = Invoke-PlainGit $cCp.Ag @("rev-parse", "HEAD")
    $remH = Invoke-PlainGit $cCp.Bare @("rev-parse", "refs/heads/feature/llm-improvements")
    $sessAfter = Get-UltronSessionState -Workspace Antigravity -SessionsDir $cCp.Sess
    Add-Result "CP1" "Commit/Push" "Authorized commit + ordinary push + ls-remote SHA verify + session complete" ($rCp.ExitCode -eq 0 -and $agH -eq $remH -and $rCp.Log -match "remote_verify=OK session_update=OK" -and (-not $sessAfter.ReadyForAutoCommit)) "exit=$($rCp.ExitCode), shaMatch=$($agH -eq $remH), ready=$($sessAfter.ReadyForAutoCommit)"

    # Test modifying file during tests aborts commit!
    $cMut = New-IsolatedCluster "cp_mut_test" -WithPython
    $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cMut.Sess -WorkspacePath $cMut.Ag -ExpectedRemote $cMut.Bare
    [System.IO.File]::WriteAllText((Join-Path $cMut.Ag "tests\test_animation_system.py"), "import unittest`nclass T(unittest.TestCase):`n    def test_mut(self):`n        open('mutated_by_test.txt','w').write('x')`n        self.assertTrue(True)`n")
    $null = End-UltronSession -Workspace Antigravity -SessionsDir $cMut.Sess -WorkspacePath $cMut.Ag -ExpectedRemote $cMut.Bare
    $hMut0 = Invoke-PlainGit $cMut.Ag @("rev-parse", "HEAD")
    $rMut = Invoke-AutoSyncSandbox -C $cMut
    Add-Result "CP2" "Commit" "Test mutating working tree aborts commit (SNAPSHOT_CHANGED_DURING_TESTS)" ($rMut.Log -match "SNAPSHOT_CHANGED_DURING_TESTS" -and (Invoke-PlainGit $cMut.Ag @("rev-parse", "HEAD")) -eq $hMut0) "aborted=$($rMut.Log -match 'SNAPSHOT_CHANGED_DURING_TESTS')"

    # Test timeout kills hung process and aborts commit!
    $cTo = New-IsolatedCluster "cp_timeout" -WithPython
    $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cTo.Sess -WorkspacePath $cTo.Ag -ExpectedRemote $cTo.Bare
    [System.IO.File]::WriteAllText((Join-Path $cTo.Ag "tests\test_animation_system.py"), "import time, unittest`nclass T(unittest.TestCase):`n    def test_hang(self): time.sleep(20)`n")
    $null = End-UltronSession -Workspace Antigravity -SessionsDir $cTo.Sess -WorkspacePath $cTo.Ag -ExpectedRemote $cTo.Bare
    $rTo = Invoke-AutoSyncSandbox -C $cTo -TestTimeoutSeconds 3
    Add-Result "CP3" "TestRunner" "Hung test timed out safely and aborted commit" ($rTo.Log -match "TEST_TIMED_OUT" -and $rTo.ExitCode -ne 0) "exit=$($rTo.ExitCode), timedOut=$($rTo.Log -match 'TEST_TIMED_OUT')"

    # Secret scan + excluded staged + missing test suite + Main protection
    $cSec = New-IsolatedCluster "cp_secret" -WithPython
    $fakeKey = "gs" + "k_" + "abcdef1234567890ABCDEF12"
    $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cSec.Sess -WorkspacePath $cSec.Ag -ExpectedRemote $cSec.Bare
    [System.IO.File]::WriteAllText((Join-Path $cSec.Ag "leak.py"), "K = '$fakeKey'`n")
    $null = End-UltronSession -Workspace Antigravity -SessionsDir $cSec.Sess -WorkspacePath $cSec.Ag -ExpectedRemote $cSec.Bare
    [System.IO.File]::WriteAllText((Join-Path $cSec.Main "main_dirty.txt"), "protect main")
    $rSec = Invoke-AutoSyncSandbox -C $cSec
    Add-Result "CP4" "Security" "Secret blocks commit without logging secret; Main dirty stays protected" ($rSec.Log -match "SECRET_DETECTED" -and (-not $rSec.Log.Contains($fakeKey)) -and $rSec.Log -match "MAIN_PROTECTED_NO_AUTO_COMMIT") "blocked=$($rSec.Log -match 'SECRET_DETECTED'), leaked=$($rSec.Log.Contains($fakeKey)), mainSafe=$($rSec.Log -match 'MAIN_PROTECTED_NO_AUTO_COMMIT')"

    # Unexpected staged file / partial staging blocks authorization & auto-commit
    $cStg = New-IsolatedCluster "cp_staged" -WithPython
    $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cStg.Sess -WorkspacePath $cStg.Ag -ExpectedRemote $cStg.Bare
    [System.IO.File]::WriteAllText((Join-Path $cStg.Ag "a.txt"), "v1`n")
    $null = End-UltronSession -Workspace Antigravity -SessionsDir $cStg.Sess -WorkspacePath $cStg.Ag -ExpectedRemote $cStg.Bare
    [System.IO.File]::WriteAllText((Join-Path $cStg.Ag "extra.txt"), "surprise`n")
    $null = Invoke-PlainGit $cStg.Ag @("add", "extra.txt")
    $rStg = Invoke-AutoSyncSandbox -C $cStg
    Add-Result "CP5" "Commit" "Unexpected staged file added after completion aborts commit" ($rStg.Log -match "CHANGED_AFTER_COMPLETION|UNEXPECTED_STAGED_CONTENT") "blocked=$($rStg.Log -match 'CHANGED_AFTER_COMPLETION|UNEXPECTED_STAGED_CONTENT')"

    # Missing test suite must fail (never silent pass)
    $cMiss = New-IsolatedCluster "cp_missing_suite" -WithPython
    $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cMiss.Sess -WorkspacePath $cMiss.Ag -ExpectedRemote $cMiss.Bare
    Remove-Item -LiteralPath (Join-Path $cMiss.Ag "tests\test_animation_system.py") -Force
    $null = End-UltronSession -Workspace Antigravity -SessionsDir $cMiss.Sess -WorkspacePath $cMiss.Ag -ExpectedRemote $cMiss.Bare
    $rMiss = Invoke-AutoSyncSandbox -C $cMiss
    Add-Result "CP6" "TestRunner" "Missing required test suite fails commit cleanly" ($rMiss.Log -match "Required test path missing" -and $rMiss.ExitCode -ne 0) "exit=$($rMiss.ExitCode), failed=$($rMiss.Log -match 'Required test path missing')"

    # ---------------- MULTI-LAPTOP SCENARIOS (1-10) ----------------
    $cML = New-IsolatedCluster "ml_cluster" -WithPython
    $laptopB = Join-Path $cML.Dir "laptopB"
    $null = Invoke-GitRaw -RepoDir $cML.Dir -Args @("clone", "-b", "feature/llm-improvements", $cML.Bare, $laptopB)
    $null = Invoke-PlainGit $laptopB @("config", "user.name", "Laptop B")
    $null = Invoke-PlainGit $laptopB @("config", "user.email", "b@example.local")

    # ML-1 & ML-6: Laptop A completes local commit while Laptop B pushes newer remote commit -> divergence blocks push, no force!
    $null = Start-UltronSession -Workspace Antigravity -SessionsDir $cML.Sess -WorkspacePath $cML.Ag -ExpectedRemote $cML.Bare
    [System.IO.File]::WriteAllText((Join-Path $cML.Ag "laptopA.txt"), "from A`n")
    $null = Invoke-PlainGit $cML.Ag @("add", "laptopA.txt")
    $null = Invoke-PlainGit $cML.Ag @("commit", "-m", "laptop A")
    $null = End-UltronSession -Workspace Antigravity -SessionsDir $cML.Sess -WorkspacePath $cML.Ag -ExpectedRemote $cML.Bare

    [System.IO.File]::WriteAllText((Join-Path $laptopB "laptopB.txt"), "from B`n")
    $null = Invoke-PlainGit $laptopB @("add", "laptopB.txt")
    $null = Invoke-PlainGit $laptopB @("commit", "-m", "laptop B")
    $null = Invoke-PlainGit $laptopB @("push", "origin", "feature/llm-improvements")
    $bSha = Invoke-PlainGit $laptopB @("rev-parse", "HEAD")

    $rML1 = Invoke-AutoSyncSandbox -C $cML
    $remStillB = (Invoke-PlainGit $cML.Bare @("rev-parse", "refs/heads/feature/llm-improvements")) -eq $bSha
    Add-Result "ML1" "MultiLaptop" "Diverged remote (Laptop B ahead) blocks push; no overwrite/force-push" ($rML1.Log -match "REMOTE_BRANCH_DIVERGED" -and $remStillB) "diverged=$($rML1.Log -match 'REMOTE_BRANCH_DIVERGED'), remoteIntact=$remStillB"

    # ML-2: Laptop B pushes while Laptop A has uncommitted changes -> untouched
    $cML2 = New-IsolatedCluster "ml2_uncomm"
    $lb2 = Join-Path $cML2.Dir "laptopB"
    $null = Invoke-GitRaw -RepoDir $cML2.Dir -Args @("clone", "-b", "feature/llm-improvements", $cML2.Bare, $lb2)
    $null = Invoke-PlainGit $lb2 @("config", "user.name", "Laptop B")
    $null = Invoke-PlainGit $lb2 @("config", "user.email", "b@example.local")
    [System.IO.File]::WriteAllText((Join-Path $lb2 "b_new.txt"), "b`n")
    $null = Invoke-PlainGit $lb2 @("add", "b_new.txt")
    $null = Invoke-PlainGit $lb2 @("commit", "-m", "b commit")
    $null = Invoke-PlainGit $lb2 @("push", "origin", "feature/llm-improvements")
    [System.IO.File]::WriteAllText((Join-Path $cML2.Ag "a_wip.txt"), "keep A wip`n")
    $rML2 = Invoke-AutoSyncSandbox -C $cML2
    Add-Result "ML2" "MultiLaptop" "Remote advance preserves Laptop A uncommitted WIP" ($rML2.Log -match "NO_COMPLETION_SIGNAL" -and (Test-Path "$($cML2.Ag)\a_wip.txt")) "kept=$(Test-Path "$($cML2.Ag)\a_wip.txt")"

    # ML-3: Two laptops modify same file -> Sync-FeatureWorkspace pauses on conflict without data loss
    $cML3 = New-IsolatedCluster "ml3_conflict"
    [System.IO.File]::WriteAllText((Join-Path $cML3.Main "README.md"), "main edit`n")
    $null = Invoke-PlainGit $cML3.Main @("commit", "-am", "main edit")
    $null = Invoke-PlainGit $cML3.Main @("push", "origin", "main")
    [System.IO.File]::WriteAllText((Join-Path $cML3.Ag "README.md"), "ag edit`n")
    $null = Invoke-PlainGit $cML3.Ag @("commit", "-am", "ag edit")
    $confPaused = $false
    try { $null = Sync-FeatureWorkspace -AgentLabel "Antigravity" -WorkspaceKey "Antigravity" -WorkspacePath $cML3.Ag -ExpectedBranch "feature/llm-improvements" -SessionsDir $cML3.Sess -LocksDir $cML3.Locks -ExpectedRemote $cML3.Bare } catch { $confPaused = ($_.Exception.Message -match "conflict") }
    $stML3 = Get-WorkspaceGitState -Name "Antigravity" -Path $cML3.Ag -ExpectedBranch "feature/llm-improvements" -ExpectedRemote $cML3.Bare
    Add-Result "ML3" "MultiLaptop" "Same-file conflict pauses cleanly preserving conflict state" ($confPaused -and $stML3.Conflicts.Count -gt 0 -and $stML3.InMerge) "paused=$confPaused, conflicts=$($stML3.Conflicts.Count)"

    # ML-4: Two laptops modify different files -> clean merge via Sync-FeatureWorkspace
    $cML4 = New-IsolatedCluster "ml4_diff_files"
    [System.IO.File]::WriteAllText((Join-Path $cML4.Main "main_only.txt"), "m`n")
    $null = Invoke-PlainGit $cML4.Main @("add", "main_only.txt")
    $null = Invoke-PlainGit $cML4.Main @("commit", "-m", "main file")
    $null = Invoke-PlainGit $cML4.Main @("push", "origin", "main")
    [System.IO.File]::WriteAllText((Join-Path $cML4.Ag "ag_only.txt"), "a`n")
    $null = Invoke-PlainGit $cML4.Ag @("add", "ag_only.txt")
    $null = Invoke-PlainGit $cML4.Ag @("commit", "-m", "ag file")
    $resML4 = Sync-FeatureWorkspace -AgentLabel "Antigravity" -WorkspaceKey "Antigravity" -WorkspacePath $cML4.Ag -ExpectedBranch "feature/llm-improvements" -SessionsDir $cML4.Sess -LocksDir $cML4.Locks -ExpectedRemote $cML4.Bare
    Add-Result "ML4" "MultiLaptop" "Different-file edits merge cleanly without losing either side" ((Test-Path "$($cML4.Ag)\main_only.txt") -and (Test-Path "$($cML4.Ag)\ag_only.txt") -and $resML4.DirtyCount -eq 0) "clean=$($resML4.DirtyCount -eq 0)"

    # ML-5: Stale local feature branch fast-forwards cleanly
    $cML5 = New-IsolatedCluster "ml5_stale_ff"
    $lb5 = Join-Path $cML5.Dir "laptopB"
    $null = Invoke-GitRaw -RepoDir $cML5.Dir -Args @("clone", "-b", "feature/llm-improvements", $cML5.Bare, $lb5)
    $null = Invoke-PlainGit $lb5 @("config", "user.name", "Laptop B")
    $null = Invoke-PlainGit $lb5 @("config", "user.email", "b@example.local")
    [System.IO.File]::WriteAllText((Join-Path $lb5 "fresh.txt"), "fresh`n")
    $null = Invoke-PlainGit $lb5 @("add", "fresh.txt")
    $null = Invoke-PlainGit $lb5 @("commit", "-m", "fresh")
    $null = Invoke-PlainGit $lb5 @("push", "origin", "feature/llm-improvements")
    $rML5 = Invoke-AutoSyncSandbox -C $cML5
    Add-Result "ML5" "MultiLaptop" "Stale clean idle branch fast-forwards cleanly" ($rML5.Log -match "FF_ORIGIN_BRANCH" -and (Test-Path "$($cML5.Ag)\fresh.txt")) "ff=$($rML5.Log -match 'FF_ORIGIN_BRANCH')"

    # ML-10: Network failure + FetchOnly mode check
    $cML10 = New-IsolatedCluster "ml10_net"
    $badRem = Join-Path $sandbox "offline_origin.git"
    $null = Invoke-PlainGit $cML10.Main @("remote", "set-url", "origin", $badRem)
    $null = Invoke-PlainGit $cML10.Ag @("remote", "set-url", "origin", $badRem)
    $null = Invoke-PlainGit $cML10.Cx @("remote", "set-url", "origin", $badRem)
    [System.IO.File]::WriteAllText((Join-Path $cML10.Ag "offline_keep.txt"), "safe")
    $rML10 = Invoke-AutoSyncSandbox -C $cML10 -OverrideRemote $badRem
    Add-Result "ML10" "MultiLaptop" "Network drop logs fetch=FAILED and preserves local files" ($rML10.Log -match "fetch=FAILED" -and (Test-Path "$($cML10.Ag)\offline_keep.txt")) "offlineHandled=$($rML10.Log -match 'fetch=FAILED')"

    # Launcher missing-exe check (must NOT leave an active session behind!)
    $cLx = New-IsolatedCluster "lx_missing_exe"
    $prevPath = $env:PATH; $env:PATH = ""
    $lxErr = $false
    try {
        & (Join-Path $wfDir "OPEN_CODEX_WORKSPACE.ps1") -VSCode -SkipSync -WorkspacePath $cLx.Cx -SessionsDir $cLx.Sess -LocksDir $cLx.Locks -ExpectedRemote $cLx.Bare 2>&1 | Out-Null
    } catch { $lxErr = $true }
    $env:PATH = $prevPath
    $cxSessAfter = Get-UltronSessionState -Workspace Codex -SessionsDir $cLx.Sess
    Add-Result "LX1" "Launcher" "Missing app executable aborts before creating orphan session" ($lxErr -and (-not $cxSessAfter.Exists)) "aborted=$lxErr, orphanCreated=$($cxSessAfter.Exists)"

    # Real-repo read-only DryRun + disabled scheduler verification
    if ($IncludeRealDryRun) {
        $task = Get-ScheduledTask -TaskName "ULTRON-AutoGitSync"
        $realLog = Join-Path $sandbox "real_dry.log"
        $realSess = Join-Path $sandbox "real_sess"
        $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $null = & (Join-Path $wfDir "AUTO_SYNC_ULTRON.ps1") -DryRun -LogPath $realLog -SessionsDir $realSess -LocksDir (Join-Path $sandbox "real_locks") 2>&1
        $rc = $LASTEXITCODE; $ErrorActionPreference = $prev
        $rl = [System.IO.File]::ReadAllText($realLog)
        Add-Result "RR1" "RealRepo" "Task disabled + PT3H intact + real DryRun read-only & protects Ag" (
            $task.State -eq "Disabled" -and
            $task.Triggers[0].Repetition.Interval -eq "PT3H" -and
            $rc -eq 0 -and
            $rl -match "SKIPPED_DRYRUN" -and
            $rl -match "workspace=Antigravity.*NO_COMPLETION_SIGNAL" -and
            $rl -match "workspace=Codex.*status=CLEAN" -and
            $rl -match "workspace=Main.*status=CLEAN"
        ) "state=$($task.State), interval=$($task.Triggers[0].Repetition.Interval), exit=$rc"
    }

    $failed = @($results | Where-Object { -not $_.Pass })
    Write-Host "`n============================================================" -ForegroundColor Cyan
    Write-Host ("TOTAL: {0}/{1} PASSED ({2} FAILED)" -f ($results.Count - $failed.Count), $results.Count, $failed.Count) -ForegroundColor $(if ($failed.Count -eq 0) { "Green" } else { "Red" })
    if ($failed.Count -gt 0) { exit 1 }
} finally {
    if (Test-Path -LiteralPath $sandbox) {
        Remove-Item -LiteralPath $sandbox -Recurse -Force -ErrorAction SilentlyContinue
    }
}
