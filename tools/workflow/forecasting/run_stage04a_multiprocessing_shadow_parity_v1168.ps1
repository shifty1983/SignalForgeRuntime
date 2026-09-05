
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_stage04a_multiprocessing_shadow_parity_v1168.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04a multiprocessing-safe shadow parity v1.0.168 failed with exit code $LASTEXITCODE"
}
