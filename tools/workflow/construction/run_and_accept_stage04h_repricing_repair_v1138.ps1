$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path

& (Join-Path $PSScriptRoot "run_market_anchored_repricing_input_adapter_repair_v1138.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04h v1.0.138 canary failed; workflow/current was NOT advanced."
}

& (Join-Path $Repo "tools\workflow\governance\accept_stage04h_repricing_v1138_and_update_workflow.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04h v1.0.138 canary passed but workflow/current update failed."
}
