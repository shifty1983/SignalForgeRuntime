$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\eligibility\accept_stage04_tracker_topology_v1067.py"

& $Python $Script --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Stage 04 tracker topology acceptance v1.0.67 failed with exit code $LASTEXITCODE"
}
