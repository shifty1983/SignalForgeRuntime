param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)
$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Updater = Join-Path $Repo "tools\workflow\update_workflow_current_acquisition_v105.py"
foreach ($P in @($Python,$Updater)) { if (-not (Test-Path $P)) { throw "Required path missing: $P" } }
& $Python -u $Updater --repository-root $Repo
if ($LASTEXITCODE -ne 0) { throw "workflow/current acquisition v1.0.5 update failed." }
