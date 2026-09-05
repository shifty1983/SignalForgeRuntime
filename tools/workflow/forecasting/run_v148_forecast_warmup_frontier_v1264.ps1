$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_forecast_warmup_frontier_v1264.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 Forecast warm-up frontier v1.0.264 failed with exit code $LASTEXITCODE"
}
