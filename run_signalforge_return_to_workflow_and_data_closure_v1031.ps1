param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\maintenance\return_to_workflow_and_close_data_v1031.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nv1.0.31 removed only known superseded scaffolding but did not write a closure lock because existing green evidence was incomplete."
    exit 2
}
if ($Rc -ne 0) {
    throw "Return-to-workflow/data-closure v1.0.31 failed. Exit code: $Rc"
}
