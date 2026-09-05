$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\state\build_01C_historical_option_state_v1050.py"

& $Python $Script `
    --repo $Repo `
    --workers 10

if ($LASTEXITCODE -ne 0) {
    throw "01C full rebuild v1.0.50 failed with exit code $LASTEXITCODE"
}
