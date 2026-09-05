$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_current_calibrated_forecast_snapshot_v1124.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Current calibrated Forecast snapshot recovery v1.0.124 failed with exit code $LASTEXITCODE"
}
