$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_search_request_from_opportunity_plus_forecast_v1125.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Opportunity + Forecast -> Structure Search Request v1.0.125 failed with exit code $LASTEXITCODE"
}
