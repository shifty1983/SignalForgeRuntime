$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_surface_target_lineage_trace_v1143.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Surface target-lineage trace v1.0.143 failed with exit code $LASTEXITCODE"
}
