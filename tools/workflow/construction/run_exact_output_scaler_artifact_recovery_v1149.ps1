$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_exact_output_scaler_artifact_recovery_v1149.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Exact output scaler artifact recovery v1.0.149 failed with exit code $LASTEXITCODE"
}
