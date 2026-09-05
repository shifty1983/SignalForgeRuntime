$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\opportunity\accept_stage03_tracker_v1060.py"

& $Python $Script --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Stage 03 tracker acceptance v1.0.60 failed with exit code $LASTEXITCODE"
}
