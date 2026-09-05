$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historical_strategy_map_contract_audit_v1082.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical strategy-map contract audit v1.0.82 failed with exit code $LASTEXITCODE"
}
