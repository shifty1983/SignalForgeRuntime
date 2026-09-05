$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_bounded_forecast_opportunity_construction_search_request_contract_v1410.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Bounded Forecast + Opportunity -> Construction/Search request contract v1.0.410 failed with exit code $LASTEXITCODE"
}
