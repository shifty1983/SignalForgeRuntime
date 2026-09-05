$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_acquisition_surface_current_cardinality_v1097.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical acquisition-surface current-cardinality replay v1.0.97 failed with exit code $LASTEXITCODE"
}
