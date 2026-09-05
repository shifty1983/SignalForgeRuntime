$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_bind_full_v1120_contract_universe_to_193_requests_v1421.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Bind full v1120 option-contract universe to 193 requests v1.0.421 failed with exit code $LASTEXITCODE"
}
