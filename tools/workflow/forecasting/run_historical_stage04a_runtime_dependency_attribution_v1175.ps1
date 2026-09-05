$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_stage04a_runtime_dependency_attribution_v1175.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical Stage 04a runtime dependency attribution v1.0.175 failed with exit code $LASTEXITCODE"
}
