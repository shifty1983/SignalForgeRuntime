$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forward_target_binding_reconciliation_v1292.py"
& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "forward-target binding reconciliation v1.0.292 failed with exit code $LASTEXITCODE"
}
