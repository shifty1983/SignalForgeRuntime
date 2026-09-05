$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_exact_upstream_constructor_recovery_v1112.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Exact upstream constructor recovery v1.0.112 failed with exit code $LASTEXITCODE"
}
