$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_surface_inverse_transform_provenance_closure_v1148.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Surface inverse-transform provenance closure v1.0.148 failed with exit code $LASTEXITCODE"
}
