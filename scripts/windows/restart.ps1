# Restart the JobiFy background task (after an update, or a change to data\server.env).
$ErrorActionPreference = "Stop"
$TaskName = "JobiFy"
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
# The task's Python may outlive the stop; end only JobiFy's own server process.
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
    Where-Object { $_.CommandLine -like "*-m jobapp serve*" -and $_.ExecutablePath -like "$Repo*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep -Seconds 3
Start-ScheduledTask -TaskName $TaskName
Write-Host "Restarted. Check http://127.0.0.1:8000/api/health in a few seconds."
