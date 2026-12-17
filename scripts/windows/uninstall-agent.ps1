# Stop and remove the JobiFy background task. Your data folder (database, logins, logs) is kept.
$ErrorActionPreference = "Stop"
Stop-ScheduledTask -TaskName "JobiFy" -ErrorAction SilentlyContinue
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
    Where-Object { $_.CommandLine -like "*-m jobapp serve*" -and $_.ExecutablePath -like "$Repo*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Unregister-ScheduledTask -TaskName "JobiFy" -Confirm:$false
Write-Host "Removed the JobiFy task. The data folder is untouched."
