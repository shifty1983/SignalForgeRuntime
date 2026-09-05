$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_stage04_physical_producer_contract_audit_v1073.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04 physical producer contract audit v1.0.73 failed with exit code $LASTEXITCODE"
}
