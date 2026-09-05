$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_current_run_construction_search_interface_v1116.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Current-run Construction/Search interface preflight v1.0.116 failed with exit code $LASTEXITCODE"
}
