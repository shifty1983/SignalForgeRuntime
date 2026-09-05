param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\maintenance\update_workflow_current_reconciliation_v1032.py"

foreach ($P in @($Python, $Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

if ($LASTEXITCODE -eq 2) {
    Write-Host "`nv1.0.32 did not update workflow/current because required accepted closure evidence was missing."
    exit 2
}
if ($LASTEXITCODE -ne 0) {
    throw "workflow/current reconciliation v1.0.32 failed. Exit code: $LASTEXITCODE"
}
