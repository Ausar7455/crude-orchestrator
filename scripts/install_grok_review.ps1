# Creates (or replaces) the hourly Windows task that offers Grok Build reviews.
# Run once:  powershell -ExecutionPolicy Bypass -File scripts\install_grok_review.ps1
# Remove:    Unregister-ScheduledTask -TaskName "crude-orchestrator grok review"
#
# Every hour it checks, invisibly, for open pull requests with commits Grok has not
# reviewed. Only then does a window open and ask you; it never reviews or posts
# anything without your yes. It stays silent until Grok Build is installed.

$name = "crude-orchestrator grok review"
$script = Join-Path $PSScriptRoot "grok_review.ps1"

# conhost --headless keeps the hourly check from flashing a window.
$action = New-ScheduledTaskAction -Execute "conhost.exe" `
    -Argument "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$script`" -Watch"
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddHours(9) -RepetitionInterval (New-TimeSpan -Hours 1)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Description "Ask before Grok Build reviews new pull request commits (scripts/grok_review.ps1)." -Force | Out-Null
Write-Output "Task '$name' is set: an invisible check every hour."
