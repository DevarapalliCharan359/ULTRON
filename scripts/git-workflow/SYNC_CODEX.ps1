<#
.SYNOPSIS
    Fetches latest GitHub updates and safely synchronizes OpenAI Codex's workspace (feature/voice-ui).
#>
param(
    [switch]$NoFetch
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
Sync-FeatureWorkspace -AgentLabel "Codex" -WorkspacePath $paths.CodexDir -ExpectedBranch "feature/voice-ui" -NoFetch:$NoFetch | Out-Null
