$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_surface_binding_semantic_reconciliation_v1142.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Surface-binding semantic reconciliation v1.0.142 failed with exit code $LASTEXITCODE"
}
