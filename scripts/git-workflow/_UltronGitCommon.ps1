# Shared non-destructive Git & workspace helpers for ULTRON multi-agent automation (Windows PowerShell 5.1)
$script:ExpectedRemoteUrl = "https://github.com/DevarapalliCharan359/ULTRON.git"
$script:BackupBaseDir = Join-Path $env:USERPROFILE ".ultron\backups"

function Get-UltronPaths {
    $gitWorkflowDir = Split-Path -Parent $PSCommandPath
    $scriptsDir = Split-Path -Parent $gitWorkflowDir
    $mainDir = Split-Path -Parent $scriptsDir
    $ultronBase = Split-Path -Parent $mainDir
    $workspacesDir = Join-Path $ultronBase "workspaces"
    return [pscustomobject]@{
        BaseDir        = $ultronBase
        MainDir        = $mainDir
        WorkspacesDir  = $workspacesDir
        AntigravityDir = (Join-Path $workspacesDir "ultron-antigravity")
        CodexDir       = (Join-Path $workspacesDir "ultron-codex")
        BackupDir      = $script:BackupBaseDir
        ExpectedRemote = $script:ExpectedRemoteUrl
    }
}

function Invoke-GitCapture {
    param(
        [Parameter(Mandatory = $true)][string]$RepoDir,
        [Parameter(Mandatory = $true)][string[]]$Args
    )
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & git -C $RepoDir @Args 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
    $stdoutLines = @($out | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] } | ForEach-Object { $_.ToString() } | Where-Object { $_ -ne "" })
    return [pscustomobject]@{
        ExitCode = $code
        Output   = (($out | ForEach-Object { $_.ToString() }) -join "`n").Trim()
        Lines    = $stdoutLines
    }
}

function Get-WorkspaceGitState {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ExpectedBranch
    )
    $exists = Test-Path -LiteralPath $Path -PathType Container
    if (-not $exists) {
        return [pscustomobject]@{
            Name           = $Name
            Path           = $Path
            ExpectedBranch = $ExpectedBranch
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
            Exists         = $true
            IsGitRepo      = $false
            Error          = "Directory is not a Git working tree."
        }
    }

    $gitDirRes = Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--git-dir")
    $gitDir = $gitDirRes.Output
    if (-not [System.IO.Path]::IsPathRooted($gitDir)) {
        $gitDir = [System.IO.Path]::GetFullPath((Join-Path $Path $gitDir))
    }

    $remoteUrl = (Invoke-GitCapture -RepoDir $Path -Args @("remote", "get-url", "origin")).Output
    $branch = (Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--abbrev-ref", "HEAD")).Output
    $headSha = (Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--short", "HEAD")).Output
    $headMsg = (Invoke-GitCapture -RepoDir $Path -Args @("log", "-1", "--format=%s", "HEAD")).Output

    $statusLines = @(Invoke-GitCapture -RepoDir $Path -Args @("status", "--porcelain")).Lines
    $conflicts = @(Invoke-GitCapture -RepoDir $Path -Args @("diff", "--name-only", "--diff-filter=U")).Lines

    $inMerge = Test-Path -LiteralPath (Join-Path $gitDir "MERGE_HEAD")
    $inRebase = (Test-Path -LiteralPath (Join-Path $gitDir "rebase-merge")) -or (Test-Path -LiteralPath (Join-Path $gitDir "rebase-apply"))
    $inCherry = Test-Path -LiteralPath (Join-Path $gitDir "CHERRY_PICK_HEAD")

    $originMainRef = Invoke-GitCapture -RepoDir $Path -Args @("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main")
    $behindMain = 0
    $aheadMain = 0
    $originMainSha = ""
    if ($originMainRef.ExitCode -eq 0) {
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

    return [pscustomobject]@{
        Name            = $Name
        Path            = $Path
        ExpectedBranch  = $ExpectedBranch
        Exists          = $true
        IsGitRepo       = $true
        RemoteUrl       = $remoteUrl
        RemoteValid     = ($remoteUrl -eq $script:ExpectedRemoteUrl)
        Branch          = $branch
        BranchValid     = ($branch -eq $ExpectedBranch)
        HeadSha         = $headSha
        HeadSubject     = $headMsg
        OriginMainSha   = $originMainSha
        AheadMain       = $aheadMain
        BehindMain      = $behindMain
        HasRemoteBranch = $hasRemoteBranch
        UnpushedCommits = $unpushed
        BehindRemote    = $behindRemote
        DirtyFiles      = $statusLines
        DirtyCount      = $statusLines.Count
        Conflicts       = $conflicts
        InMerge         = $inMerge
        InRebase        = $inRebase
        InCherryPick    = $inCherry
        VenvOk          = $venvOk
        VenvPython      = $venvPy
        VenvInfo        = $venvVer
        Error           = ""
    }
}

function Invoke-SafeFetchOrigin {
    param([Parameter(Mandatory = $true)][string]$RepoDir)
    $res = Invoke-GitCapture -RepoDir $RepoDir -Args @("fetch", "origin", "--prune")
    return $res
}

function Sync-FeatureWorkspace {
    param(
        [Parameter(Mandatory = $true)][string]$AgentLabel,
        [Parameter(Mandatory = $true)][string]$WorkspacePath,
        [Parameter(Mandatory = $true)][string]$ExpectedBranch,
        [switch]$NoFetch
    )
    $paths = Get-UltronPaths
    $state = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch
    if (-not $state.IsGitRepo) {
        throw "[$AgentLabel] Invalid workspace at '$WorkspacePath': $($state.Error)"
    }
    if (-not $state.RemoteValid) {
        throw "[$AgentLabel] Origin remote mismatch. Expected '$($paths.ExpectedRemote)', got '$($state.RemoteUrl)'."
    }
    if ($state.InMerge -or $state.InRebase -or $state.InCherryPick -or $state.Conflicts.Count -gt 0) {
        throw "[$AgentLabel] Active merge/rebase/conflict detected in '$WorkspacePath'. Resolve manually before syncing."
    }
    if (-not $state.BranchValid) {
        throw "[$AgentLabel] Workspace is on '$($state.Branch)' instead of expected '$ExpectedBranch'."
    }
    if ($state.DirtyCount -gt 0) {
        Write-Warning "[$AgentLabel] Uncommitted changes detected ($($state.DirtyCount) item(s)):"
        $state.DirtyFiles | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
        throw "[$AgentLabel] Stopping sync to protect local uncommitted work. Review, commit, or back up changes before syncing."
    }

    if (-not $NoFetch) {
        Write-Host "[$AgentLabel] Fetching latest GitHub changes from origin..." -ForegroundColor Cyan
        $fetchRes = Invoke-SafeFetchOrigin -RepoDir $WorkspacePath
        if ($fetchRes.ExitCode -ne 0) {
            throw "[$AgentLabel] git fetch origin failed: $($fetchRes.Output)"
        }
    }

    $state = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch
    if ($state.HasRemoteBranch -and $state.BehindRemote -gt 0) {
        if ($state.UnpushedCommits -eq 0) {
            Write-Host "[$AgentLabel] Fast-forwarding '$ExpectedBranch' with origin/$ExpectedBranch ($($state.BehindRemote) commit(s))..." -ForegroundColor Cyan
            $ff = Invoke-GitCapture -RepoDir $WorkspacePath -Args @("merge", "--ff-only", "origin/$ExpectedBranch")
            if ($ff.ExitCode -ne 0) {
                throw "[$AgentLabel] Could not fast-forward origin/$ExpectedBranch cleanly: $($ff.Output)"
            }
        } else {
            Write-Warning "[$AgentLabel] Branch '$ExpectedBranch' has $($state.UnpushedCommits) local commit(s) and is $($state.BehindRemote) behind origin/$ExpectedBranch."
        }
    }

    $state = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch
    if ($state.BehindMain -gt 0) {
        Write-Host "[$AgentLabel] Merging latest approved origin/main ($($state.OriginMainSha)) into '$ExpectedBranch' ($($state.BehindMain) commit(s) behind)..." -ForegroundColor Cyan
        $mg = Invoke-GitCapture -RepoDir $WorkspacePath -Args @("merge", "--no-edit", "origin/main")
        if ($mg.ExitCode -ne 0) {
            $post = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch
            if ($post.Conflicts.Count -gt 0) {
                Write-Warning "[$AgentLabel] Merge paused on conflicts so no work is overwritten. Conflicting file(s):"
                $post.Conflicts | ForEach-Object { Write-Host "  CONFLICT: $_" -ForegroundColor Red }
                throw "[$AgentLabel] Resolve conflicts carefully in '$WorkspacePath', run tests, and commit merge."
            }
            throw "[$AgentLabel] Sync merge halted: $($mg.Output)"
        }
        Write-Host "[$AgentLabel] Synchronized cleanly with origin/main ($($state.OriginMainSha))." -ForegroundColor Green
    } else {
        Write-Host "[$AgentLabel] Already up to date with approved origin/main ($($state.OriginMainSha))." -ForegroundColor Green
    }

    $final = Get-WorkspaceGitState -Name $AgentLabel -Path $WorkspacePath -ExpectedBranch $ExpectedBranch
    Write-Host "[$AgentLabel] Ready at $($final.Branch) @ $($final.HeadSha) (ahead of main: $($final.AheadMain), unpushed: $($final.UnpushedCommits))." -ForegroundColor Green
    return $final
}
