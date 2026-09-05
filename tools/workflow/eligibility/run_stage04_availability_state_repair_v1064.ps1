$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Installer = Join-Path $Repo "tools\workflow\eligibility\install_stage04_availability_state_repair_v1064.py"
$Runner = Join-Path $Repo "tools\workflow\eligibility\run_stage04_feature_native_eligibility_v1064.py"

& $Python $Installer --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04 availability-state repair v1.0.64 installation failed with exit code $LASTEXITCODE"
}

& $Python $Runner --repo $Repo --workers 10
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04 feature-native eligibility v1.0.64 failed with exit code $LASTEXITCODE"
}
