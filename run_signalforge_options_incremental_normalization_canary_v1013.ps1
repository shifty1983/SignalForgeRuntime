param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\run_options_incremental_normalization_canary_v1013.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python `
    -u `
    $Runner `
    --repository-root $Repo `
    --canary-symbol SPY `
    --canary-year 2026 `
    --canary-quarter 2 `
    --canary-stream at_time_quote `
    --target-year 2026 `
    --target-quarter 3

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nIncremental normalization canary stopped on the bounded blocker above."
    exit 2
}
if ($Rc -ne 0) {
    throw "Options incremental normalization canary v1.0.13 failed. Exit code: $Rc"
}
