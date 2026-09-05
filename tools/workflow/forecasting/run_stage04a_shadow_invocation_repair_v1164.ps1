
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_stage04a_shadow_invocation_repair_v1164.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04a shadow invocation repair v1.0.164 failed with exit code $LASTEXITCODE"
}
