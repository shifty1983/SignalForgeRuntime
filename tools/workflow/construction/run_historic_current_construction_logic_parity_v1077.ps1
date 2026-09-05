$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historic_current_construction_logic_parity_v1077.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historic -> current Construction logic parity v1.0.77 failed with exit code $LASTEXITCODE"
}
