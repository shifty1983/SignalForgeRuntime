$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_completed_proxy_contract_reconciliation_v1250.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 completed-proxy contract reconciliation v1.0.250 failed with exit code $LASTEXITCODE"
}
