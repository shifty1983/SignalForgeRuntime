$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_surface_factor_inverse_transform_recovery_v1147.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Surface factor inverse-transform recovery v1.0.147 failed with exit code $LASTEXITCODE"
}
