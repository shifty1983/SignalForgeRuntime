$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\state\build_01C_historical_option_state_v1049.py"
$Output = Join-Path $Repo "artifacts\current_run\01_state\option_behavior_canary_v1049"

$Shards = @(
    "AAXJ_2021Q2",
    "GLD_2024Q1",
    "SPY_2026Q1",
    "QQQ_2026Q2"
) -join ","

& $Python $Script `
    --repo $Repo `
    --workers 4 `
    --output-dir $Output `
    --shards $Shards

if ($LASTEXITCODE -ne 0) {
    throw "01C canary failed with exit code $LASTEXITCODE"
}
