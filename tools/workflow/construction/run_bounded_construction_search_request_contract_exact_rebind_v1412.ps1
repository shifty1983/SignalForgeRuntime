$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_bounded_construction_search_request_contract_exact_rebind_v1412.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Bounded Construction/Search request contract exact rebind v1.0.412 failed with exit code $LASTEXITCODE"
}
