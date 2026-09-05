$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_stage22_and_stressed_outcome_contract_v1109.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 22 + stressed outcome contract recovery v1.0.109 failed with exit code $LASTEXITCODE"
}
