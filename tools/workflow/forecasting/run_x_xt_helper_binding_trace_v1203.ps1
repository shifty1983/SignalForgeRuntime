$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_x_xt_helper_binding_trace_v1203.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "x/xt helper binding trace v1.0.203 failed with exit code $LASTEXITCODE"
}
