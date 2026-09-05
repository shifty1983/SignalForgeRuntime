$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_contract_level_surface_binding_design_v1146.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Contract-level surface binding design v1.0.146 failed with exit code $LASTEXITCODE"
}
