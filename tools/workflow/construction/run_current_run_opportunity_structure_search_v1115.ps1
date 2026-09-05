$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_current_run_opportunity_structure_search_v1115.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Current-run Opportunity -> Structure Search Request v1.0.115 failed with exit code $LASTEXITCODE"
}
