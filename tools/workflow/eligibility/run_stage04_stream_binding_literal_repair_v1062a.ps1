$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Installer = Join-Path $Repo "tools\workflow\eligibility\install_stage04_stream_binding_literal_repair_v1062a.py"
$Runner = Join-Path $Repo "tools\workflow\eligibility\run_stage04_feature_native_eligibility_v1062a.py"

& $Python $Installer --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04 stream binding literal repair v1.0.62a installation failed with exit code $LASTEXITCODE"
}

& $Python $Runner --repo $Repo --workers 10
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04 feature-native eligibility v1.0.62a failed with exit code $LASTEXITCODE"
}
