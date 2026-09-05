$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path

& (Join-Path $PSScriptRoot "run_structure_valuation_spot_authority_repair_v1141.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04j v1.0.141 repair failed; workflow/current was NOT advanced."
}

& (Join-Path $Repo "tools\workflow\governance\accept_stage04j_valuation_canary_v1141_and_update_workflow.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04j v1.0.141 canary passed but workflow/current update failed."
}
