$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "accept_stage04j_valuation_canary_v1140_and_update_workflow.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04j v1.0.140 canary acceptance/workflow update failed with exit code $LASTEXITCODE"
}
