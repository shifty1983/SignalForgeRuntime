$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_state_forecast_opportunity_anchor_recovery_v1111.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "State -> Forecast -> Opportunity anchor recovery v1.0.111 failed with exit code $LASTEXITCODE"
}
