
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_bounded_historical_surface_adapter_canary_v1169.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Bounded historical surface adapter canary v1.0.169 failed with exit code $LASTEXITCODE"
}
