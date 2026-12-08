<#
.SYNOPSIS
    Registers adlos-ai as a Windows Scheduled Task that starts automatically at user logon.
.EXAMPLE
    .\install-task.ps1 -BinaryPath "C:\Tools\adlos-ai.exe"
#>
param(
    [Parameter(Mandatory = $false)]
    [string]$BinaryPath = "$env:LOCALAPPDATA\adlos-ai\adlos-ai.exe",

    [Parameter(Mandatory = $false)]
    [string]$TaskName = "AdlosAI-Bridge"
)

if (-not (Test-Path $BinaryPath)) {
    Write-Error "Binary not found at '$BinaryPath'. Pass -BinaryPath with the full path to adlos-ai.exe."
    exit 1
}

$action = New-ScheduledTaskAction -Execute $BinaryPath
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "End-to-end encrypted Adlos Messenger bridge for local LLMs" `
    -Force

Write-Host "Registered scheduled task '$TaskName' for '$BinaryPath'."
Write-Host "Start it immediately with: Start-ScheduledTask -TaskName '$TaskName'"
