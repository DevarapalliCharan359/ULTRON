<#
.SYNOPSIS
    Registers or updates the persistent 3-hour Windows Task Scheduler job for ULTRON Git/GitHub synchronization.
#>
param(
    [string]$TaskName = "ULTRON-AutoGitSync",
    [int]$IntervalHours = 3,
    [int]$SettleSeconds = 120
)

$ErrorActionPreference = 'Stop'
$syncScript = Join-Path $PSScriptRoot "AUTO_SYNC_ULTRON.ps1"
if (-not (Test-Path -LiteralPath $syncScript -PathType Leaf)) {
    throw "Synchronization script not found: $syncScript"
}

$arg = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$syncScript`" -SettleSeconds $SettleSeconds"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg -WorkingDirectory $PSScriptRoot

$startAt = (Get-Date).AddMinutes(2)
$triggerInterval = New-ScheduledTaskTrigger -Once -At $startAt -RepetitionInterval (New-TimeSpan -Hours $IntervalHours) -RepetitionDuration (New-TimeSpan -Days 3650)

$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -Hidden `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 25)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $triggerInterval `
    -Settings $settings `
    -Description "ULTRON automated $IntervalHours-hour Git validation, commit, and GitHub synchronization across Main, Antigravity, and Codex workspaces." `
    -Force | Out-Null

$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Host "Registered Scheduled Task : $TaskName" -ForegroundColor Green
Write-Host "Interval                  : Every $IntervalHours hours (StartWhenAvailable missed-run recovery)"
Write-Host "Next Scheduled Run        : $($info.NextRunTime)"
Write-Host "Script                    : $syncScript"
