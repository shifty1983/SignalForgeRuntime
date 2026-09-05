$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_stage05_v1073_adapted_contract_universe_semantics_v1417.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Stage05 v1073 adapted-contract universe semantics v1.0.417 failed with exit code $LASTEXITCODE"
}
