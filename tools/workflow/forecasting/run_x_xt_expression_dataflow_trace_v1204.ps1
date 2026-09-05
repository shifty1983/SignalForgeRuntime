$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_x_xt_expression_dataflow_trace_v1204.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "x/xt expression dataflow trace v1.0.204 failed with exit code $LASTEXITCODE"
}
