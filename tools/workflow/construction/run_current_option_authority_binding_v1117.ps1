$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_current_option_authority_binding_v1117.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Current Options authority binding reconciliation v1.0.117 failed with exit code $LASTEXITCODE"
}
