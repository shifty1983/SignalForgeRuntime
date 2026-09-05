$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "accept_stage04h_repricing_v1138_and_update_workflow.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04h v1.0.138 acceptance/workflow update failed with exit code $LASTEXITCODE"
}
