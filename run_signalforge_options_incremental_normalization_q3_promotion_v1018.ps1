param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\promote_options_incremental_normalization_q3_v1018.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nv1.0.18 did not leave a partially accepted promotion. Review the bounded blocker above."
    exit 2
}
if ($Rc -ne 0) {
    throw "Options 2026Q3 normalized authority promotion v1.0.18 failed. Exit code: $Rc"
}
