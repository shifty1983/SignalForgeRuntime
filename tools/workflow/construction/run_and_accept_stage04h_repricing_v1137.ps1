$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path

& (Join-Path $PSScriptRoot "run_market_anchored_repricing_canary_v1137.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04h canary failed; workflow/current was NOT advanced."
}

& (Join-Path $Repo "tools\workflow\governance\accept_stage04h_repricing_and_update_workflow_v1137.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04h canary passed but workflow/current acceptance update failed."
}
