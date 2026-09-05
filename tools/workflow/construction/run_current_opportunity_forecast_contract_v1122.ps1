$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_current_opportunity_forecast_contract_v1122.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Current Opportunity forecast-contract reconciliation v1.0.122 failed with exit code $LASTEXITCODE"
}
