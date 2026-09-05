$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\forecast\accept_stage02_tracker_v1058.py"

& $Python $Script --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Stage 02 tracker acceptance v1.0.58 failed with exit code $LASTEXITCODE"
}
