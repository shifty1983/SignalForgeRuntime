$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_profile_full_v1120_and_bind_search_dimensions_v1422.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Profile full v1120 universe + bind search dimensions v1.0.422 failed with exit code $LASTEXITCODE"
}
