# Creates (or replaces) the Windows reminder for the weekly API and consensus figures.
# Run once:  powershell -ExecutionPolicy Bypass -File scripts\install_reminder.ps1
# Remove:    Unregister-ScheduledTask -TaskName "crude-orchestrator weekly estimates"
#
# Tuesday 5:00 pm: after API's 4:30 pm Eastern release. It opens the two free
# calendar pages and asks for the numbers. Wednesday 9:00 am: before EIA's
# 10:30 am release; it closes at once if Tuesday's figures are already typed
# (that is what --only-if-missing does), and asks again after a holiday delay.
# Times are this computer's local time, which should be US Eastern.
# If the computer was off or asleep, it runs as soon as it wakes.

$name = "crude-orchestrator weekly estimates"
$launcher = Join-Path $PSScriptRoot "weekly_estimates.cmd"

$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$launcher`" --only-if-missing`""
$triggers = @(
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Tuesday -At "5:00 PM"),
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Wednesday -At "9:00 AM")
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings `
    -Description "Type the API weekly crude change and the EIA consensus (python -m run.enter_estimates)." -Force |
    Out-Null
Write-Output "Reminder '$name' is set: Tuesday 5:00 pm and Wednesday 9:00 am."
