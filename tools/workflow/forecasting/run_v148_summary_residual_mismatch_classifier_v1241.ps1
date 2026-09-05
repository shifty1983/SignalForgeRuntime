$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_summary_residual_mismatch_classifier_v1241.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 residual summary-mismatch classifier v1.0.241 failed with exit code $LASTEXITCODE"
}
