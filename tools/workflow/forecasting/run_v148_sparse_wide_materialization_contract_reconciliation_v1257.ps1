$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_sparse_wide_materialization_contract_reconciliation_v1257.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 sparse-wide materialization contract reconciliation v1.0.257 failed with exit code $LASTEXITCODE"
}
