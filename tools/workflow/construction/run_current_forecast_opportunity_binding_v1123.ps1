$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_current_forecast_opportunity_binding_v1123.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Current Forecast -> Opportunity binding reconciliation v1.0.123 failed with exit code $LASTEXITCODE"
}
