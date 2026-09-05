$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_construction_search_hard_cap_policy_workflow_closure_v1427.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Construction/Search hard search-cap policy workflow closure v1.0.427 failed with exit code $LASTEXITCODE"
}
