$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path

& (Join-Path $PSScriptRoot "run_forecast_conditioned_structure_valuation_canary_v1140.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04j v1.0.140 canary failed; workflow/current was NOT advanced."
}

& (Join-Path $Repo "tools\workflow\governance\accept_stage04j_valuation_canary_v1140_and_update_workflow.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04j v1.0.140 canary passed but workflow/current update failed."
}
