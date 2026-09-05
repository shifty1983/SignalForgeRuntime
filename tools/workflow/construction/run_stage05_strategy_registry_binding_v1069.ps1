$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Installer = Join-Path $Repo "tools\workflow\construction\install_stage05_strategy_registry_binding_v1069.py"
$Runner = Join-Path $Repo "tools\workflow\construction\run_stage05_construction_preflight_v1069.py"

& $Python $Installer --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 strategy-registry binding repair v1.0.69 installation failed with exit code $LASTEXITCODE"
}

& $Python $Runner --repo $Repo --workers 10
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 Construction preflight v1.0.69 failed with exit code $LASTEXITCODE"
}
