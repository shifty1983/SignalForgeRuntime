
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_stage04a_surgical_redirect_parity_guard_fix_v1166.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04a surgical redirect parity guard fix v1.0.166 failed with exit code $LASTEXITCODE"
}
