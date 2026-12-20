# Update JobiFy to the latest version of the branch it was cloned from, then restart it. (The Windows version of
# scripts/update.sh.)
#
#   git pull; powershell -ExecutionPolicy Bypass -File scripts\windows\update.ps1     the first time, or by hand
#   Profile > App updates                                                              afterwards (-FromApp)
#
# Steps: refuse local edits, back up the database, fast-forward the branch, reinstall Python packages if they
# changed, rebuild the screens beside the live ones and swap them in, restart the JobiFy task, and wait for the new
# version to answer. If it does not come up healthy, everything goes back to the previous version.
# Progress goes to data\update\state.json (read by the app) and data\logs\update.log.
param(
    [switch]$FromApp,
    [string]$HealthUrl = "http://127.0.0.1:8000/api/health",
    [int]$HealthWait = 90
)
$ErrorActionPreference = "Continue"
# The startup task may run without Git or Node.js on its PATH: add their usual install folders.
foreach ($dir in @("$env:ProgramFiles\Git\cmd", "${env:ProgramFiles(x86)}\Git\cmd", "$env:LOCALAPPDATA\Programs\Git\cmd",
                   "$env:ProgramFiles\nodejs")) {
    if ($dir -and (Test-Path $dir) -and -not (($env:Path -split ';') -contains $dir)) { $env:Path = "$dir;$env:Path" }
}
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Repo
$Data = Join-Path $Repo "data"
foreach ($d in "update", "backups", "logs") { New-Item -ItemType Directory -Force -Path (Join-Path $Data $d) | Out-Null }
$StateFile = Join-Path $Data "update\state.json"
$LogFile = Join-Path $Data "logs\update.log"
$Py = Join-Path $Repo ".venv\Scripts\python.exe"
$script:FromV = ""; $script:ToV = ""; $script:Old = ""; $script:New = ""

function Say($msg) { $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg"; Write-Host $line; Add-Content -Path $LogFile -Value $line }
function State($phase, $msg) {
    $obj = [ordered]@{ phase = $phase; message = $msg; from_version = $script:FromV; to_version = $script:ToV;
                       updated_at = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ") }
    $tmp = "$StateFile.tmp"
    ($obj | ConvertTo-Json -Compress) | Set-Content -Path $tmp -Encoding UTF8
    Move-Item -Force $tmp $StateFile
    Say "[$phase] $msg"
}
function Fail($msg) { State "failed" $msg; exit 1 }
function Git { & git @args 2>&1 | ForEach-Object { Add-Content -Path $LogFile -Value "$_" }; return $LASTEXITCODE }
function GitOut { (& git @args 2>$null | Out-String).Trim() }
function VersionOf($text) { if ($text -match '(?m)^version = "(.*)"') { $Matches[1] } else { "" } }

function Healthy($version) {
    $deadline = (Get-Date).AddSeconds($HealthWait)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 3
            if ($r.version -eq $version) { return $true }
        } catch { }
        Start-Sleep -Seconds 3
    }
    return $false
}

function Restart-App {
    $task = Get-ScheduledTask -TaskName "JobiFy" -ErrorAction SilentlyContinue
    if (-not $task) { return 2 }
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "restart.ps1") *>> $LogFile
    return $LASTEXITCODE
}

function Deps {
    if ((Get-Command uv -ErrorAction SilentlyContinue) -and (Test-Path "uv.lock")) {
        & uv sync --frozen --quiet *>> $LogFile
    } else {
        & $Py -m pip install --quiet -e . *>> $LogFile
    }
    return ($LASTEXITCODE -eq 0)
}

function Build($lock) {
    Push-Location frontend
    try {
        if ((-not (Test-Path node_modules)) -or $lock) { & npm ci --no-audit --no-fund *>> $LogFile; if ($LASTEXITCODE) { return $false } }
        if (Test-Path dist-next) { Remove-Item -Recurse -Force dist-next }
        & npx tsc -b *>> $LogFile; if ($LASTEXITCODE) { return $false }
        & npx vite build --outDir dist-next --emptyOutDir *>> $LogFile; if ($LASTEXITCODE) { return $false }
    } finally { Pop-Location }
    if (Test-Path frontend\dist-prev) { Remove-Item -Recurse -Force frontend\dist-prev }
    if (Test-Path frontend\dist) { Move-Item frontend\dist frontend\dist-prev }
    Move-Item frontend\dist-next frontend\dist
    return $true
}

function Changed([string[]]$paths) {
    if ($script:Old -eq $script:New) { return $true }  # run by hand after a pull: rebuild everything
    & git diff --quiet $script:Old $script:New -- @paths
    return ($LASTEXITCODE -ne 0)
}

function Rollback($why) {
    State "rolling_back" "$why Going back to $($script:FromV)."
    Git reset --quiet --hard $script:Old | Out-Null
    if (Test-Path frontend\dist-prev) {
        if (Test-Path frontend\dist) { Remove-Item -Recurse -Force frontend\dist }
        Move-Item frontend\dist-prev frontend\dist
    }
    if (Changed @("pyproject.toml", "uv.lock")) { Deps | Out-Null }
    Restart-App | Out-Null
    if (Healthy $script:FromV) { State "rolled_back" "$why JobiFy is back on $($script:FromV)." }
    else { State "failed" "$why Going back to $($script:FromV) did not start either. Check data\logs\update.log." }
    exit 1
}

$script:FromV = VersionOf (Get-Content -Raw pyproject.toml)
$script:ToV = $script:FromV
State "fetching" "Checking GitHub"
if (GitOut status --porcelain --untracked-files=no) { Fail "This copy has local edits. Commit or undo them, then try again." }
if (-not (GitOut rev-parse --abbrev-ref --symbolic-full-name "@{u}")) { Fail "This copy is not linked to a GitHub branch." }
if ((Git fetch --quiet) -ne 0) { Fail "Could not reach GitHub." }
& git merge-base --is-ancestor HEAD "@{u}"
if ($LASTEXITCODE -ne 0) { Fail "This copy has its own commits, so the update cannot be applied on top." }

$script:Old = GitOut rev-parse HEAD
if (-not $FromApp) {
    $orig = GitOut rev-parse -q --verify ORIG_HEAD
    if ($orig) { & git merge-base --is-ancestor $orig HEAD; if ($LASTEXITCODE -eq 0) { $script:Old = $orig } }
}
$script:New = GitOut rev-parse "@{u}"
$script:ToV = VersionOf (GitOut show "@{u}:pyproject.toml")

foreach ($d in "frontend\dist-next", "frontend\dist-prev") { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
State "backup" "Backing up your data"
$db = Join-Path $Data "jobapp.db"
if (Test-Path $db) {
    $dest = Join-Path $Data "backups\jobapp-$(Get-Date -Format 'yyyyMMdd-HHmm')-before-$($script:ToV).db"
    & $Py -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()" $db $dest
    if ($LASTEXITCODE -ne 0) { Fail "Could not back up the database." }
}

State "pulling" "Downloading $($script:ToV)"
if ((Git merge --quiet --ff-only "@{u}") -ne 0) { Fail "Could not apply the update." }

if (Changed @("pyproject.toml", "uv.lock")) {
    State "installing" "Installing Python packages"
    if (-not (Deps)) { Rollback "Installing Python packages failed." }
}
if (Changed @("frontend")) {
    State "building" "Building the screens"
    if (-not (Build (Changed @("frontend/package-lock.json")))) { Rollback "Building the screens failed." }
}

State "restarting" "Restarting JobiFy"
$rc = Restart-App
if ($rc -eq 2) {
    State "done_restart_needed" "Updated to $($script:ToV). Start JobiFy again to use it (it is not running as the background task)."
    exit 0
}
State "checking" "Waiting for $($script:ToV) to start"
if (Healthy $script:ToV) {
    if (Test-Path frontend\dist-prev) { Remove-Item -Recurse -Force frontend\dist-prev }
    State "done" "Updated to $($script:ToV)."
    exit 0
}
Rollback "$($script:ToV) did not start."
