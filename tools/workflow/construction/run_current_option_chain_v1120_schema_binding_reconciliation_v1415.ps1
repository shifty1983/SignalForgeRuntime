$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_current_option_chain_v1120_schema_binding_reconciliation_v1415.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Current option chain v1120 schema/binding reconciliation v1.0.415 failed with exit code $LASTEXITCODE"
}
