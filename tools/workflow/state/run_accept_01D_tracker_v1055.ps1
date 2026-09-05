$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\state\accept_01D_tracker_v1055.py"

& $Python $Script --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "01D tracker acceptance v1.0.55 failed with exit code $LASTEXITCODE"
}
