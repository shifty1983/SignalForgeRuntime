$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_july10_fast_history_shadow_parity_v1246.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 July10 fast-history Forecast parity v1.0.246 failed with exit code $LASTEXITCODE"
}
