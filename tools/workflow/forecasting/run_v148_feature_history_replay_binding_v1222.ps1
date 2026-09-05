$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_feature_history_replay_binding_v1222.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 feature-history replay binding v1.0.222 failed with exit code $LASTEXITCODE"
}
