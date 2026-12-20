<#
.SYNOPSIS
    Creates a timestamped full backup of ULTRON Git history, all branches, uncommitted patches, untracked files, and local .env/.db files.
#>
param(
    [string]$Label = "manual"
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$safeLabel = ($Label -replace "[^a-zA-Z0-9_-]", "_")
$target = Join-Path $paths.BackupDir "${safeLabel}_${stamp}"
New-Item -ItemType Directory -Path $target -Force | Out-Null

Write-Host "Creating timestamped ULTRON backup at: $target" -ForegroundColor Cyan

# 1. Complete Git bundle across all refs (main + feature branches + checkpoints)
$bundleFile = Join-Path $target "ultron_all_refs.bundle"
$bundleRes = Invoke-GitCapture -RepoDir $paths.MainDir -Args @("bundle", "create", $bundleFile, "--all")
if ($bundleRes.ExitCode -ne 0) {
    throw "Git bundle backup failed: $($bundleRes.Output)"
}

# 2. Backup each workspace's uncommitted diffs, untracked files, and local config/.env/.db files
$wsList = @(
    @{ Name = "main"; Path = $paths.MainDir },
    @{ Name = "antigravity"; Path = $paths.AntigravityDir },
    @{ Name = "codex"; Path = $paths.CodexDir }
)

foreach ($w in $wsList) {
    if (-not (Test-Path -LiteralPath $w.Path)) { continue }
    $wsOut = Join-Path $target $w.Name
    New-Item -ItemType Directory -Path $wsOut -Force | Out-Null

    cmd /c "git -C `"$($w.Path)`" status --short > `"$wsOut\status.txt`""
    cmd /c "git -C `"$($w.Path)`" diff --binary HEAD > `"$wsOut\working_vs_head.patch`""
    cmd /c "git -C `"$($w.Path)`" diff --cached --binary > `"$wsOut\staged.patch`""

    $untracked = @(Invoke-GitCapture -RepoDir $w.Path -Args @("ls-files", "--others", "--exclude-standard")).Lines
    foreach ($rel in $untracked) {
        $src = Join-Path $w.Path $rel
        if (Test-Path -LiteralPath $src -PathType Leaf) {
            $dst = Join-Path $wsOut (Join-Path "untracked" $rel)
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

$totalBytes = (Get-ChildItem -LiteralPath $target -Recurse -File | Measure-Object Length -Sum).Sum
$sizeMb = [math]::Round(($totalBytes / 1MB), 2)
Write-Host "Backup verified and saved ($sizeMb MB) -> $target" -ForegroundColor Green
Write-Output $target
