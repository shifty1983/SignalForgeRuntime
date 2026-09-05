$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "validate_current_workflow_contract_v1136.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Validate current workflow contract v1.0.136 failed with exit code $LASTEXITCODE"
}
