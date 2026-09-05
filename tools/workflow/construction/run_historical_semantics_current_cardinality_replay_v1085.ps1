$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_semantics_current_cardinality_replay_v1085.py"

& python $Runner --repo $Repo --workers 10
if ($LASTEXITCODE -ne 0) {
    throw "Historical semantics current cardinality replay v1.0.85 failed with exit code $LASTEXITCODE"
}
