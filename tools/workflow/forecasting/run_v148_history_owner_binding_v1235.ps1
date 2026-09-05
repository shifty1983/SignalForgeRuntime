$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_history_owner_binding_v1235.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 history owner binding v1.0.235 failed with exit code $LASTEXITCODE"
}
