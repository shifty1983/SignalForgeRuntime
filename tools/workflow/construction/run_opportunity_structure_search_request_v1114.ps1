$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_opportunity_structure_search_request_v1114.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Opportunity -> Structure Search Request adapter v1.0.114 failed with exit code $LASTEXITCODE"
}
