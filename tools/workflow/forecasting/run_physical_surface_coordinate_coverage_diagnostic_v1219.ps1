$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_physical_surface_coordinate_coverage_diagnostic_v1219.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Physical surface coordinate coverage diagnostic v1.0.219 failed with exit code $LASTEXITCODE"
}
