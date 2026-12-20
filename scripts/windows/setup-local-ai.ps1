# Optional: set up JobiFy's free local AI on Windows (private email drafts, answer matching, inbox sorting).
# Installs Ollama with winget if it is missing (asks first), then downloads the two models JobiFy uses
# (about 3.6 GB). You can also download the models from the app: Profile > Email & AI > Local > Download models.
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\setup-local-ai.ps1
$ErrorActionPreference = "Continue"
$Writer = "hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M"
$Embed = "hf.co/ggml-org/embeddinggemma-300M-GGUF"

function Find-Ollama {
    $cmd = Get-Command ollama -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @("$env:LOCALAPPDATA\Programs\Ollama\ollama.exe", "$env:ProgramFiles\Ollama\ollama.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}
function Test-Ollama {
    try { Invoke-WebRequest -Uri "http://127.0.0.1:11434/api/tags" -UseBasicParsing -TimeoutSec 3 | Out-Null; return $true }
    catch { return $false }
}

$Ollama = Find-Ollama
if (-not $Ollama) {
    Write-Host "Ollama (the free app that runs the local AI) isn't installed."
    $answer = Read-Host "Install it now with winget (winget install Ollama.Ollama)? [y/N]"
    if ($answer -match '^[yY]') {
        winget install --id Ollama.Ollama -e
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
        $Ollama = Find-Ollama
    }
    if (-not $Ollama) {
        Write-Host "Skipped. Install Ollama from https://ollama.com/download, open it, then run this script again."
        exit 0
    }
}

if (-not (Test-Ollama)) {
    Write-Host "Starting Ollama..."
    Start-Process -FilePath $Ollama -ArgumentList "serve" -WindowStyle Hidden
    for ($i = 0; $i -lt 30 -and -not (Test-Ollama); $i++) { Start-Sleep -Seconds 1 }
}
if (-not (Test-Ollama)) {
    Write-Host "Ollama isn't running. Open the Ollama app, then run this script again."
    exit 1
}

& $Ollama pull $Writer
if ($LASTEXITCODE -eq 0) { & $Ollama pull $Embed }
if ($LASTEXITCODE -ne 0) { Write-Host "A model download failed; run this script again to resume."; exit 1 }
Write-Host "Done. In JobiFy: Profile > Email & AI > Local."
