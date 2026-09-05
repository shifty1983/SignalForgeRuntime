$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_v1332_sidecar_producer_native_label_availability_reconciliation_v1386.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Forecast v1332 sidecar producer-native label availability reconciliation v1.0.386 failed with exit code $LASTEXITCODE"
}
