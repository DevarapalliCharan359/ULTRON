<#
.SYNOPSIS
    Fetches latest GitHub updates and safely synchronizes OpenAI Codex's workspace (feature/voice-ui).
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
Sync-FeatureWorkspace -AgentLabel "Codex" -WorkspaceKey "Codex" -WorkspacePath $paths.CodexDir -ExpectedBranch "feature/voice-ui" -SessionsDir $SessionsDir -LocksDir $LocksDir -NoFetch:$NoFetch -DryRun:$DryRun | Out-Null
