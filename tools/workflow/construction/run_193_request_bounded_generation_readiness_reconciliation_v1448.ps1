$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_193_request_bounded_generation_readiness_reconciliation_v1448.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "193-request bounded generation readiness reconciliation v1.0.448 failed with exit code $LASTEXITCODE"
}
