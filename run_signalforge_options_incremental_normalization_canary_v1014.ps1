param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\run_options_incremental_normalization_canary_v1014.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python `
    -u `
    $Runner `
    --repository-root $Repo `
    --symbol SPY `
    --year 2026 `
    --quarter 2 `
    --stream at_time_quote

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nv1.0.14 stopped only on the bounded canary blocker above."
    exit 2
}
if ($Rc -ne 0) {
    throw "Options incremental normalization canary v1.0.14 failed. Exit code: $Rc"
}
