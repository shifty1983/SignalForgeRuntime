$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_producer_native_forecast_semantic_contract_v1134.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Producer-native Forecast semantic contract v1.0.134 failed with exit code $LASTEXITCODE"
}
