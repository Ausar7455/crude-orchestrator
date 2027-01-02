# Checks API key end dates (python -m run.keys) and asks you to renew what is due.
#
#   powershell -ExecutionPolicy Bypass -File scripts\key_check.ps1          (check and ask now)
#   powershell -ExecutionPolicy Bypass -File scripts\key_check.ps1 -Watch   (used by the daily task)
#
# With -Watch it stays invisible unless a key is due or the check itself fails,
# then opens a window that asks. Nothing is renewed without your y.

param([switch]$Watch)

$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
Set-Location $repo

if ($Watch) {
    & $python -m run.keys --watch
    if ($LASTEXITCODE -eq 0) { exit 0 }
    Start-Process powershell.exe -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`""
    exit 0
}

& $python -m run.keys renew
Read-Host "Press Enter to close"
