$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_opportunity_stage03_strategy_family_executable_reference_reconciliation_v1407.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Opportunity Stage 03 strategy-family executable reference reconciliation v1.0.407 failed with exit code $LASTEXITCODE"
}
