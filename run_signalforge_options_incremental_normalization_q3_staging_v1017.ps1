param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$Workers = 4
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\build_options_incremental_normalization_q3_staging_v1017.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python `
    -u `
    $Runner `
    --repository-root $Repo `
    --workers $Workers `
    --year 2026 `
    --quarter 3

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nv1.0.17 preserved the staged Q3 candidate and stopped only on the reported blocker."
    exit 2
}
if ($Rc -ne 0) {
    throw "Bounded 2026Q3 normalization staging v1.0.17 failed. Exit code: $Rc"
}
