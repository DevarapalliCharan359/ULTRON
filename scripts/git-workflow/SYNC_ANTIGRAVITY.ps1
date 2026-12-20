<#
.SYNOPSIS
    Fetches latest GitHub updates and safely synchronizes Antigravity's workspace (feature/llm-improvements).
#>
param(
    [switch]$NoFetch
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "_UltronGitCommon.ps1")

$paths = Get-UltronPaths
Sync-FeatureWorkspace -AgentLabel "Antigravity" -WorkspacePath $paths.AntigravityDir -ExpectedBranch "feature/llm-improvements" -NoFetch:$NoFetch | Out-Null
