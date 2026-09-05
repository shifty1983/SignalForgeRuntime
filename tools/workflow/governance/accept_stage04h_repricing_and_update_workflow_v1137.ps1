$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "accept_stage04h_repricing_and_update_workflow_v1137.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04h acceptance / workflow update v1.0.137 failed with exit code $LASTEXITCODE"
}
