$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_validator_canary_mismatch_reconciliation_v1131.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Validator canary mismatch reconciliation v1.0.131 failed with exit code $LASTEXITCODE"
}
