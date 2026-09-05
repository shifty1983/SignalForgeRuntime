
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_nonserialized_scaler_parameter_mapping_v1152.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Nonserialized target-scaler parameter mapping v1.0.152 failed with exit code $LASTEXITCODE"
}
