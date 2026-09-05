$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_v1333_logical_two_file_calibration_execution_v1393.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Forecast v1333 logical two-file calibration execution v1.0.393 failed with exit code $LASTEXITCODE"
}
