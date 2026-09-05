$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_x_xt_argument_origin_trace_v1205.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "x/xt argument-origin trace v1.0.205 failed with exit code $LASTEXITCODE"
}
