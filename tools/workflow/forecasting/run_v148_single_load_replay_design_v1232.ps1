$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_single_load_replay_design_v1232.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 single-load replay design v1.0.232 failed with exit code $LASTEXITCODE"
}
