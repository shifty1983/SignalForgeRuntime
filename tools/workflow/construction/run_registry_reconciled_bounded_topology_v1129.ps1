$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_registry_reconciled_bounded_topology_v1129.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Registry-reconciled bounded Construction topology v1.0.129 failed with exit code $LASTEXITCODE"
}
