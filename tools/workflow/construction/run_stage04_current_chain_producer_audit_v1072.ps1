$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_stage04_current_chain_producer_audit_v1072.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04 current-chain producer audit v1.0.72 failed with exit code $LASTEXITCODE"
}
