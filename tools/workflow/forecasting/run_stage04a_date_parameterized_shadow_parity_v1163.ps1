
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_stage04a_date_parameterized_shadow_parity_v1163.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04a date-parameterized shadow parity v1.0.163 failed with exit code $LASTEXITCODE"
}
