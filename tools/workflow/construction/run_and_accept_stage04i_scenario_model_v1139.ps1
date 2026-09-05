$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path

& (Join-Path $PSScriptRoot "run_forecast_conditioned_scenario_model_canary_v1139.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04i v1.0.139 canary failed; workflow/current was NOT advanced."
}

& (Join-Path $Repo "tools\workflow\governance\accept_stage04i_scenario_model_v1139_and_update_workflow.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04i v1.0.139 canary passed but workflow/current update failed."
}
