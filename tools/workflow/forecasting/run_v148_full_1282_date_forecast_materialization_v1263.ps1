$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_full_1282_date_forecast_materialization_v1263.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 FULL 1,282-date Forecast materialization v1.0.263 failed or was interrupted with exit code $LASTEXITCODE"
}
