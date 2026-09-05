$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_full_forecast_eligible_materialization_v1265.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 FULL Forecast-eligible historical materialization v1.0.265 failed or was interrupted with exit code $LASTEXITCODE"
}
