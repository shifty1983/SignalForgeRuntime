$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historical_holding_period_source_contract_v1084.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical holding-period source contract audit v1.0.84 failed with exit code $LASTEXITCODE"
}
