param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\map_incremental_normalization_interfaces_v1012.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nInterface map stopped only on the exact bound-file blocker above."
    exit 2
}
if ($Rc -ne 0) {
    throw "Incremental normalization interface map v1.0.12 failed. Exit code: $Rc"
}
