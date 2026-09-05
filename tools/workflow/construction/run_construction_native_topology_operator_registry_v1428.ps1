$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_construction_native_topology_operator_registry_v1428.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Construction-native topology operator registry v1.0.428 failed with exit code $LASTEXITCODE"
}
