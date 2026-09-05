$ErrorActionPreference = "Stop"
$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Script = Join-Path $Repo "tools\workflow\eligibility\run_stage04_feature_native_eligibility_v1061.py"
& $Python $Script --repo $Repo --workers 10
if ($LASTEXITCODE -ne 0) { throw "Stage 04 feature-native eligibility v1.0.61 failed with exit code $LASTEXITCODE" }
