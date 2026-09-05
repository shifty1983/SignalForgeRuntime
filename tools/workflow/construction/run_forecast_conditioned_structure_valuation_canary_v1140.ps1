$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_conditioned_structure_valuation_canary_v1140.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Forecast-conditioned structure valuation canary v1.0.140 failed with exit code $LASTEXITCODE"
}
