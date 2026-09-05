$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Installer = Join-Path $Repo "tools\workflow\forecast\install_stage02_v1057_repair.py"
$Runner = Join-Path $Repo "tools\workflow\forecast\run_stage02_forecast_v1057.py"

& $Python $Installer --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 02 v1.0.57 repair install failed with exit code $LASTEXITCODE"
}

& $Python $Runner `
    --repo $Repo `
    --mode full `
    --workers 10 `
    --hard-free-gib 70 `
    --min-free-ram-gib 30

if ($LASTEXITCODE -ne 0) {
    throw "Stage 02 Forecast v1.0.57 failed with exit code $LASTEXITCODE"
}
