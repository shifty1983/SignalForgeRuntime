$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\construction\run_stage05_construction_preflight_v1069.py"

& $Python $Script --repo $Repo --workers 10
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 Construction preflight v1.0.69 failed with exit code $LASTEXITCODE"
}
