$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_contract_id_minimal_enrichment_canary_v1286.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo --workers 8
if ($LASTEXITCODE -ne 0) {
    throw "contract_id minimal enrichment canary v1.0.286 failed with exit code $LASTEXITCODE"
}
