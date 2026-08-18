param(
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$projectRoot = (Get-Location).Path
$env:PYTHONPATH = $projectRoot
$demoUrl = "http://127.0.0.1:$Port/demo"
$mainWorktreeRoot = $null
$defaultMainRoot = Join-Path "D:\" ("{0}{1}ai{2}{3}" -f [char]25945, [char]22521, [char]39033, [char]30446)

try {
    $gitCommonDir = (& git rev-parse --path-format=absolute --git-common-dir 2>$null).Trim()
    if ($LASTEXITCODE -eq 0 -and $gitCommonDir) {
        $mainWorktreeRoot = Split-Path -Parent $gitCommonDir
    }
} catch {
}

function Test-DemoUrl {
    param([string]$Url)
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
        return $response.StatusCode -ge 200 -and $response.StatusCode -lt 500
    } catch {
        return $false
    }
}

$listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count -gt 0) {
    if (Test-DemoUrl $demoUrl) {
        Write-Host "Dev server is already running:" -ForegroundColor Green
        Write-Host $demoUrl -ForegroundColor Cyan
        exit 0
    }

    $pids = ($listeners | Select-Object -ExpandProperty OwningProcess -Unique) -join ", "
    Write-Host "Port $Port is occupied, but $demoUrl is not reachable." -ForegroundColor Yellow
    Write-Host "Owning process id(s): $pids" -ForegroundColor Yellow
    Write-Host "If this is a stale dev server, run: Stop-Process -Id <PID> -Force" -ForegroundColor Yellow
    exit 1
}

$pythonCandidates = @(
    (Join-Path $projectRoot ".venv\Scripts\python.exe"),
    $env:EDU_AI_VENV_PYTHON,
    $(if ($mainWorktreeRoot) { Join-Path $mainWorktreeRoot ".venv\Scripts\python.exe" }),
    (Join-Path $defaultMainRoot ".venv\Scripts\python.exe"),
    "python"
) | Where-Object { $_ -and $_.Trim() -ne "" }

$pythonCommand = $null
foreach ($candidate in $pythonCandidates) {
    try {
        & $candidate --version *> $null
        if ($LASTEXITCODE -eq 0) {
            $pythonCommand = $candidate
            break
        }
    } catch {
    }
}

if (-not $pythonCommand) {
    Write-Host "No usable Python was found. Install dependencies or set EDU_AI_VENV_PYTHON." -ForegroundColor Red
    exit 1
}

Write-Host "Using Python: $pythonCommand" -ForegroundColor Green
Write-Host "Preparing database tables..." -ForegroundColor Green
& $pythonCommand -m app.scripts.create_tables
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "Ensuring demo accounts..." -ForegroundColor Green
& $pythonCommand -m app.scripts.seed_demo_data
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "Ensuring demo knowledge review queue..." -ForegroundColor Green
& $pythonCommand -m app.scripts.seed_knowledge_data
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "Starting dev server:" -ForegroundColor Green
Write-Host $demoUrl -ForegroundColor Cyan
Write-Host "Keep this PowerShell window open. Closing it stops the website." -ForegroundColor Yellow
& $pythonCommand -m uvicorn app.main:app --reload --host 127.0.0.1 --port $Port
