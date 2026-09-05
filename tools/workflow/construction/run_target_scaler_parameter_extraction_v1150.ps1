$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_target_scaler_parameter_extraction_v1150.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Target scaler parameter extraction v1.0.150 failed with exit code $LASTEXITCODE"
}
