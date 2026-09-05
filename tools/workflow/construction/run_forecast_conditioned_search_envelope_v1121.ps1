$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_conditioned_search_envelope_v1121.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Forecast-conditioned search-envelope diagnostic v1.0.121 failed with exit code $LASTEXITCODE"
}
