# Store a secret in Windows Credential Manager (keyring service "jobapp"). Prompts without echo.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\windows\set-secret.ps1 google_client_secret
param([Parameter(Mandatory = $true)][ValidateSet("google_client_secret", "session_secret")][string]$Name)
$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Py = Join-Path $Repo ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Missing $Py. Run 'uv sync' in $Repo first (see docs\windows.md)." }
$code = @'
import getpass, sys
import keyring
value = getpass.getpass()
if not value.strip():
    sys.exit("Empty value; nothing saved.")
keyring.set_password("jobapp", sys.argv[1], value)
print("Saved.")
'@
& $Py -c $code $Name
