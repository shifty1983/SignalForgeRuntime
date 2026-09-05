
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_transform_path_semantic_reconciliation_v1155.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.0.148 transform-path semantic reconciliation v1.0.155 failed with exit code $LASTEXITCODE"
}
