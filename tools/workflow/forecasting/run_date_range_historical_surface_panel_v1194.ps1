$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_date_range_historical_surface_panel_v1194.py"

& python $Runner --repo $Repo --workers 4
if ($LASTEXITCODE -ne 0) {
    throw "Date-range historical surface panel v1.0.194 failed with exit code $LASTEXITCODE"
}
