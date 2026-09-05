$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_q3_normalized_authority_surface_canary_v1281.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo --workers 4
if ($LASTEXITCODE -ne 0) {
    throw "Q3 normalized-authority surface canary v1.0.281 failed with exit code $LASTEXITCODE"
}
