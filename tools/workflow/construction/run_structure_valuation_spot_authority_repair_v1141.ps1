$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_structure_valuation_spot_authority_repair_v1141.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Structure valuation spot-authority repair v1.0.141 failed with exit code $LASTEXITCODE"
}
