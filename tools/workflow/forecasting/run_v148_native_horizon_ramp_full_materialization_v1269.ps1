$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_native_horizon_ramp_full_materialization_v1269.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 Windows-safe full historical materialization v1.0.269 failed or was interrupted with exit code $LASTEXITCODE"
}
