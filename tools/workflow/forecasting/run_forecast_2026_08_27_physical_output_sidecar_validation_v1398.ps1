$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_2026_08_27_physical_output_sidecar_validation_v1398.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Forecast 2026-08-27 physical output sidecar validation v1.0.398 failed with exit code $LASTEXITCODE"
}
