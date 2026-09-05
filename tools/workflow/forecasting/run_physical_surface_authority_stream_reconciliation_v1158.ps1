
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_physical_surface_authority_stream_reconciliation_v1158.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Physical surface authority stream reconciliation v1.0.158 failed with exit code $LASTEXITCODE"
}
