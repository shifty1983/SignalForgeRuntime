$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_restricted_scaler_state_extraction_v1151.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Restricted exact-scaler state extraction v1.0.151 failed with exit code $LASTEXITCODE"
}
