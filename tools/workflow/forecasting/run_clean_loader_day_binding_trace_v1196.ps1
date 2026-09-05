$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_clean_loader_day_binding_trace_v1196.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Clean loader DAY binding trace v1.0.196 failed with exit code $LASTEXITCODE"
}
