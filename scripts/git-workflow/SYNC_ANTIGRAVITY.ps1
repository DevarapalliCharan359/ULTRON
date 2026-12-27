<#
.SYNOPSIS
    Fetches latest GitHub updates and safely synchronizes Antigravity's workspace (feature/llm-improvements).
#>
param(
    [switch]$NoFetch,
    [switch]$DryRun,
    [string]$SessionsDir = "",
    [string]$LocksDir = ""
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
Sync-FeatureWorkspace -AgentLabel "Antigravity" -WorkspaceKey "Antigravity" -WorkspacePath $paths.AntigravityDir -ExpectedBranch "feature/llm-improvements" -SessionsDir $SessionsDir -LocksDir $LocksDir -NoFetch:$NoFetch -DryRun:$DryRun | Out-Null
