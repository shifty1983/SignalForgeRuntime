$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_physical_surface_panel_v1212.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical physical surface panel v1.0.212 failed with exit code $LASTEXITCODE"
}
