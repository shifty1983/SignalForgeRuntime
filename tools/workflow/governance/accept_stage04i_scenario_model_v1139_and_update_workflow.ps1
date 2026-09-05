$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "accept_stage04i_scenario_model_v1139_and_update_workflow.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04i v1.0.139 acceptance/workflow update failed with exit code $LASTEXITCODE"
}
