# Run JobiFy in the background on Windows: starts when you sign in to Windows, restarts if it stops,
# keeps the PC awake while it runs, and writes logs to data\logs. (The Windows version of install-agent.sh.)
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\install-agent.ps1 `
#       -OwnerEmail you@gmail.com -PublicBaseUrl https://<pc>.<tailnet>.ts.net -GoogleClientId <client-id>
param(
    [Parameter(Mandatory = $true)][string]$OwnerEmail,
    [string]$PublicBaseUrl = "http://127.0.0.1:8000",
    [Parameter(Mandatory = $true)][string]$GoogleClientId
)
$ErrorActionPreference = "Stop"
$TaskName = "JobiFy"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Pyw = Join-Path $Repo ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $Pyw)) { throw "Missing $Pyw. Run 'uv sync' in $Repo first (see docs\windows.md)." }
if (-not (Test-Path (Join-Path $Repo "frontend\dist\index.html"))) {
    throw "Build the phone app first: cd frontend; npm ci; npm run build (see docs\windows.md)."
}
$Data = Join-Path $Repo "data"
New-Item -ItemType Directory -Force -Path (Join-Path $Data "logs") | Out-Null

# Settings the server reads at start (none of them is a secret: those live in Credential Manager).
$EnvFile = Join-Path $Data "server.env"
@(
    "JOBAPP_OWNER_EMAIL=$OwnerEmail",
    "JOBAPP_PUBLIC_BASE_URL=$PublicBaseUrl",
    "JOBAPP_GOOGLE_CLIENT_ID=$GoogleClientId"
) | Set-Content -Path $EnvFile -Encoding UTF8
Write-Host "Wrote $EnvFile"

$Action = New-ScheduledTaskAction -Execute $Pyw -WorkingDirectory $Repo `
    -Argument "-m jobapp serve --env-file `"$EnvFile`" --log-dir `"$(Join-Path $Data 'logs')`""
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
# Runs as you, only while you're signed in: the app's Chrome windows need your desktop.
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Principal $Principal -Description "JobiFy job app server (127.0.0.1:8000)" -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Started the '$TaskName' task. Open http://127.0.0.1:8000 in a minute."
Write-Host "Restart it:   powershell -ExecutionPolicy Bypass -File scripts\windows\restart.ps1"
Write-Host "Remove it:    powershell -ExecutionPolicy Bypass -File scripts\windows\uninstall-agent.ps1"
Write-Host "Logs:         $Data\logs\server-<date>.log (one a day, kept 14 days)"

# Optional local AI: offered once, only when Ollama isn't set up yet.
if (-not (Get-Command ollama -ErrorAction SilentlyContinue) -and -not (Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe")) {
    $answer = Read-Host "Optional: set up the free local AI now (Ollama + about 3.6 GB of models)? [y/N]"
    if ($answer -match '^[yY]') { & (Join-Path $PSScriptRoot "setup-local-ai.ps1") }
    else { Write-Host "Later: powershell -ExecutionPolicy Bypass -File scripts\windows\setup-local-ai.ps1" }
}
