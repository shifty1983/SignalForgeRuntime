$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_stage05_104940_reduction_predicate_reconciliation_v1418.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Stage05 104,940 reduction predicate reconciliation v1.0.418 failed with exit code $LASTEXITCODE"
}
