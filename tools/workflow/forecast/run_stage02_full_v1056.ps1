$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\forecast\run_stage02_forecast_v1056.py"

& $Python $Script `
    --repo $Repo `
    --mode full `
    --workers 10 `
    --hard-free-gib 70 `
    --min-free-ram-gib 30

if ($LASTEXITCODE -ne 0) {
    throw "Stage 02 Forecast v1.0.56 failed with exit code $LASTEXITCODE"
}
