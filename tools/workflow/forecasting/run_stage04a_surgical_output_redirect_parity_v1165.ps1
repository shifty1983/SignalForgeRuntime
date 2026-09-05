
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_stage04a_surgical_output_redirect_parity_v1165.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04a surgical output redirect parity v1.0.165 failed with exit code $LASTEXITCODE"
}
