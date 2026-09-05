$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_horizon_repricing_api_canary_v1135.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Horizon repricing API canary v1.0.135 failed with exit code $LASTEXITCODE"
}
