$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\state\build_01C_historical_option_state_v1050.py"
$Output = Join-Path $Repo "artifacts\current_run\01_state\option_behavior_v1050_receipt_canary"

& $Python $Script `
    --repo $Repo `
    --workers 1 `
    --output-dir $Output `
    --shards "SPY_2026Q3"

if ($LASTEXITCODE -ne 0) {
    throw "01C v1.0.50 receipt-authority canary failed with exit code $LASTEXITCODE"
}
