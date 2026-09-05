$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_july10_final_proxy_forecast_parity_v1252.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 July10 final-proxy Forecast parity v1.0.252 failed with exit code $LASTEXITCODE"
}
