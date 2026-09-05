$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_bounded_v148_historical_replay_v1223.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Bounded v1.4.8 historical replay v1.0.223 failed with exit code $LASTEXITCODE"
}
