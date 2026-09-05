$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\state\build_01C_historical_option_state_v1051.py"
$Output = Join-Path $Repo "artifacts\current_run\01_state\option_behavior_v1051_order_canary"

& $Python $Script `
    --repo $Repo `
    --workers 1 `
    --output-dir $Output `
    --shards "QQQ_2026Q3"

if ($LASTEXITCODE -ne 0) {
    throw "01C v1.0.51 promoted-order canary failed with exit code $LASTEXITCODE"
}
