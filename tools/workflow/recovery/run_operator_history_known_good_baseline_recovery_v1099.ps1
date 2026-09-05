$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_operator_history_known_good_baseline_recovery_v1099.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Operator-history known-good baseline recovery v1.0.99 failed with exit code $LASTEXITCODE"
}
