$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_one_request_current_date_bounded_construction_canary_v1440.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "One-request current-date bounded Construction canary v1.0.440 failed with exit code $LASTEXITCODE"
}
