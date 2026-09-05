$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_contract_id_constructor_recovery_canary_v1287.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo --workers 8
if ($LASTEXITCODE -ne 0) {
    throw "contract_id constructor recovery canary v1.0.287 failed with exit code $LASTEXITCODE"
}
