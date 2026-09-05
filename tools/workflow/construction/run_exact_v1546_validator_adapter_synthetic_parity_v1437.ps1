$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_exact_v1546_validator_adapter_synthetic_parity_v1437.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Exact frozen v1.5.46 validator adapter + synthetic parity v1.0.437 failed with exit code $LASTEXITCODE"
}
