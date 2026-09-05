$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_acquisition_surface_current_cardinality_v1096.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical acquisition-surface current-cardinality replay v1.0.96 failed with exit code $LASTEXITCODE"
}
