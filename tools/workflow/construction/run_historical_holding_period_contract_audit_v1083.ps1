$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historical_holding_period_contract_audit_v1083.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical holding-period contract audit v1.0.83 failed with exit code $LASTEXITCODE"
}
