$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_physical_surface_observation_materializer_v1193.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Physical surface observation materializer v1.0.193 failed with exit code $LASTEXITCODE"
}
