$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_native_horizon_ramp_full_materialization_v1267.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 native-horizon-ramp full historical materialization v1.0.267 failed or was interrupted with exit code $LASTEXITCODE"
}
