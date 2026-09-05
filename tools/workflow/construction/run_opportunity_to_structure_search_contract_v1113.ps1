$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_opportunity_to_structure_search_contract_v1113.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Opportunity -> Structure Search contract audit v1.0.113 failed with exit code $LASTEXITCODE"
}
