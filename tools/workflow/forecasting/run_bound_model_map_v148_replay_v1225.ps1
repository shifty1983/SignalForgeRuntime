$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_bound_model_map_v148_replay_v1225.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Bound-model-map v1.4.8 replay v1.0.225 failed with exit code $LASTEXITCODE"
}
