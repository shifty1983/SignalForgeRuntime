$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_rowpath_and_chronology_hotpath_audit_v1238.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 row-path + chronology hot-path audit v1.0.238 failed with exit code $LASTEXITCODE"
}
