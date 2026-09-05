$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_cursor_boundary_residual_trace_v1243.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 cursor/eligible-row residual trace v1.0.243 failed with exit code $LASTEXITCODE"
}
