$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_conditioned_scenario_model_canary_v1139.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Forecast-conditioned scenario model canary v1.0.139 failed with exit code $LASTEXITCODE"
}
