$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\state\accept_01C_tracker_v1053.py"

& $Python $Script --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "01C tracker acceptance v1.0.53 failed with exit code $LASTEXITCODE"
}
