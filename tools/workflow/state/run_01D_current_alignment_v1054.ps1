$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\state\run_01D_current_alignment_v1054.py"

& $Python $Script --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "01D current alignment v1.0.54 failed with exit code $LASTEXITCODE"
}
