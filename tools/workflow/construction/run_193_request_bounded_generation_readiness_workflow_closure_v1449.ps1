$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_193_request_bounded_generation_readiness_workflow_closure_v1449.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "193-request bounded generation readiness workflow closure v1.0.449 failed with exit code $LASTEXITCODE"
}
