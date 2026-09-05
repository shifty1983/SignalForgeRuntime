param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [Parameter(Mandatory=$true)][string]$Date,
    [string]$Symbol = "SPY",
    [int]$Workers = 1
)
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\acquire_thetadata_incremental_v105.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

Write-Host "`n--- current-day ThetaClient-only Options canary v1.0.5 ---"
Write-Host "date:         $Date"
Write-Host "symbol:       $Symbol"
Write-Host "workers:      $Workers"
Write-Host "transport:    existing certified ThetaClient only"
Write-Host "new REST:     NONE"
Write-Host "ThetaTerminal:NONE"
Write-Host "force:        FALSE"

& $Python `
    -u `
    $Runner `
    --repository-root $Repo `
    --start-date $Date `
    --end-date $Date `
    --symbols $Symbol `
    --workers $Workers

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nCurrent-day ThetaClient canary stopped at an explicit blocker."
    exit 2
}
if ($Rc -ne 0) {
    throw "v1.0.5 ThetaClient current-day canary failed. Exit code: $Rc"
}
