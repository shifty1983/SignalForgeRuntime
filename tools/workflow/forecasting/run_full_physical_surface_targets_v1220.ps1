$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_full_physical_surface_targets_v1220.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Full physical surface panels + forward targets v1.0.220 failed with exit code $LASTEXITCODE"
}
