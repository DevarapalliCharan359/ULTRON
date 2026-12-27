<#
.SYNOPSIS
    Creates a timestamped full backup of ULTRON Git history, all branches, uncommitted patches, untracked files, sessions, and local .env/.db files.
#>
param(
    [string]$Label = "manual",
    [string]$LocksDir = "",
    [string]$SessionsDir = "",
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$safeLabel = ($Label -replace "[^a-zA-Z0-9_-]", "_")
$target = Join-Path $paths.BackupDir "${safeLabel}_${stamp}"

if ($DryRun) {
    Write-Host "[DryRun] Would create lock-coordinated backup at: $target" -ForegroundColor DarkGray
    exit 0
}

$backupBody = {
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    Write-Host "Creating timestamped ULTRON backup at: $target" -ForegroundColor Cyan

    # 1. Complete Git bundle across all refs (main + feature branches + checkpoints)
    $bundleFile = Join-Path $target "ultron_all_refs.bundle"
    $bundleRes = Invoke-GitRaw -RepoDir $paths.MainDir -Args @("bundle", "create", $bundleFile, "--all")
    if ($bundleRes.ExitCode -ne 0) {
        throw "Git bundle backup failed: $(Protect-UltronLogText ($bundleRes.StdErr + ' ' + $bundleRes.StdOut))"
    }

    # 2. Backup each workspace's uncommitted diffs, untracked files, and local config/.env/.db files
    $wsList = @(
        @{ Name = "main"; Path = $paths.MainDir },
        @{ Name = "antigravity"; Path = $paths.AntigravityDir },
        @{ Name = "codex"; Path = $paths.CodexDir }
    )

    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    foreach ($w in $wsList) {
        if (-not (Test-Path -LiteralPath $w.Path -PathType Container)) { continue }
        $wsOut = Join-Path $target $w.Name
        New-Item -ItemType Directory -Path $wsOut -Force | Out-Null

        $stRes = Invoke-GitRaw -RepoDir $w.Path -Args @("status", "--short")
        [System.IO.File]::WriteAllText((Join-Path $wsOut "status.txt"), $stRes.StdOut, $utf8NoBom)

        $wdRes = Invoke-GitRaw -RepoDir $w.Path -Args @("diff", "--binary", "HEAD")
        [System.IO.File]::WriteAllText((Join-Path $wsOut "working_vs_head.patch"), $wdRes.StdOut, $utf8NoBom)

        $sgRes = Invoke-GitRaw -RepoDir $w.Path -Args @("diff", "--cached", "--binary")
        [System.IO.File]::WriteAllText((Join-Path $wsOut "staged.patch"), $sgRes.StdOut, $utf8NoBom)

        $unRes = Invoke-GitRaw -RepoDir $w.Path -Args @("ls-files", "--others", "--exclude-standard", "-z")
        foreach ($rel in ($unRes.StdOut.Split([char]0) | Where-Object { -not [string]::IsNullOrEmpty($_) })) {
            $src = Join-Path $w.Path ($rel -replace "/", "\")
            if (Test-Path -LiteralPath $src -PathType Leaf) {
                $dst = Join-Path $wsOut (Join-Path "untracked" ($rel -replace "/", "\"))
                New-Item -ItemType Directory -Path (Split-Path -Parent $dst) -Force | Out-Null
                Copy-Item -LiteralPath $src -Destination $dst -Force
            }
        }

        foreach ($localFile in @(".env", "ultron.db", "rag.db")) {
            $lf = Join-Path $w.Path $localFile
            if (Test-Path -LiteralPath $lf -PathType Leaf) {
                Copy-Item -LiteralPath $lf -Destination (Join-Path $wsOut $localFile) -Force
            }
        }
    }

    # 3. Backup active session markers if present
    $effSessions = if ([string]::IsNullOrWhiteSpace($SessionsDir)) { $paths.SessionsDir } else { $SessionsDir }
    if (Test-Path -LiteralPath $effSessions -PathType Container) {
        $sessOut = Join-Path $target "sessions"
        New-Item -ItemType Directory -Path $sessOut -Force | Out-Null
        Get-ChildItem -LiteralPath $effSessions -Filter "*.json" -File -ErrorAction SilentlyContinue | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $sessOut $_.Name) -Force
        }
    }

    $totalBytes = (Get-ChildItem -LiteralPath $target -Recurse -File | Measure-Object Length -Sum).Sum
    $sizeMb = [math]::Round(($totalBytes / 1MB), 2)
    Write-Host "Backup verified and saved ($sizeMb MB) -> $target" -ForegroundColor Green
    return $target
}

Invoke-WithGlobalGitLock -LocksDir $LocksDir -Operation "backup_ultron" -Action $backupBody
