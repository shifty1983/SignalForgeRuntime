$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_diagonal_distinct_strike_frozen_grammar_reconciliation_v1438.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Diagonal distinct-strike frozen-grammar reconciliation v1.0.438 failed with exit code $LASTEXITCODE"
}
