$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_population_193_request_bounded_construction_generation_v1451.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Population-wide 193-request bounded Construction generation v1.0.451 failed with exit code $LASTEXITCODE"
}
