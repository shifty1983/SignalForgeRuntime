$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_frozen_v1546_validator_surface_reconciliation_v1436.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Frozen v1.5.46 validator-surface reconciliation v1.0.436 failed with exit code $LASTEXITCODE"
}
