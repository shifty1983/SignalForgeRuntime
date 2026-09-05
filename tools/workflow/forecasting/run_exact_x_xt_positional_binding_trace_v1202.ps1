$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_exact_x_xt_positional_binding_trace_v1202.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Exact x/xt positional binding trace v1.0.202 failed with exit code $LASTEXITCODE"
}
