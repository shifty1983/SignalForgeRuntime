$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_surface_target_metadata_recovery_v1145.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Surface target metadata recovery v1.0.145 failed with exit code $LASTEXITCODE"
}
