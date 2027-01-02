# Creates (or replaces) the daily Windows task that checks API key end dates.
# Run once:  powershell -ExecutionPolicy Bypass -File scripts\install_key_check.ps1
# Remove:    Unregister-ScheduledTask -TaskName "crude-orchestrator key check"
#
# Every day at 9:00 am, invisibly; if the computer was off, as soon as it wakes.
# A window opens only when a key ends within three weeks or Claude refuses it.

$name = "crude-orchestrator key check"
$script = Join-Path $PSScriptRoot "key_check.ps1"

# conhost --headless keeps the daily check from flashing a window.
$action = New-ScheduledTaskAction -Execute "conhost.exe" `
    -Argument "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$script`" -Watch"
$trigger = New-ScheduledTaskTrigger -Daily -At "9:00 AM"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Description "Ask before an API key runs out (python -m run.keys)." -Force | Out-Null
Write-Output "Task '$name' is set: an invisible check every day at 9:00 am."
