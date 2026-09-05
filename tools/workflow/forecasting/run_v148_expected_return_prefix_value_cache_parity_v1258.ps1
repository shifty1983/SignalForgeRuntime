$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_expected_return_prefix_value_cache_parity_v1258.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 expected_return prefix-value cache parity v1.0.258 failed with exit code $LASTEXITCODE"
}
