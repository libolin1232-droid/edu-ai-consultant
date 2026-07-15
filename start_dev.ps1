$env:PYTHONPATH = (Get-Location).Path
$venvPython = Join-Path (Get-Location) ".venv\Scripts\python.exe"
$pythonCommand = "python"

if (Test-Path $venvPython) {
    & $venvPython --version *> $null
    if ($LASTEXITCODE -eq 0) {
        $pythonCommand = $venvPython
    } else {
        Write-Host "The bundled virtual environment is unavailable; using the local Python runtime." -ForegroundColor Yellow
    }
}

& $pythonCommand -m app.scripts.create_tables
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
& $pythonCommand -m uvicorn app.main:app --reload
