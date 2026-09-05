$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_adaptive_expiry_search_envelope_v1127.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Adaptive-expiry search-envelope diagnostic v1.0.127 failed with exit code $LASTEXITCODE"
}
