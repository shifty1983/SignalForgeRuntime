$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\opportunity\run_stage03_opportunity_v1059.py"

& $Python $Script --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Stage 03 Opportunity v1.0.59 failed with exit code $LASTEXITCODE"
}
