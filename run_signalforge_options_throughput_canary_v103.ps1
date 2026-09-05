param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [Parameter(Mandatory=$true)][string]$Date,
    [int]$SampleCount = 10,
    [int]$Workers = 4,
    [string]$HistoricalAnchorDate = "2026-08-24"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Selector = Join-Path $Repo `
    "tools\workflow\options\select_thetadata_throughput_canary_v103.py"
$Runner = Join-Path $Repo `
    "tools\workflow\options\acquire_thetadata_incremental_v103.py"

foreach ($P in @($Python,$Selector,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

$OutDir = Join-Path $Repo `
    "artifacts\current_run\00_sources\options\thetadata_throughput_instrumentation_v103"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$Selection = Join-Path $OutDir "throughput_canary_selection_v103.json"

Write-Host "`n--- select representative ThetaData throughput canary ---"
& $Python `
    -u `
    $Selector `
    --repository-root $Repo `
    --sample-count $SampleCount `
    --anchor-date $HistoricalAnchorDate `
    --output $Selection

if ($LASTEXITCODE -ne 0) {
    throw "Throughput canary selection failed."
}

$Payload = Get-Content $Selection -Raw | ConvertFrom-Json
$Symbols = [string]$Payload.symbols_csv

if (-not $Symbols) {
    throw "Canary selection returned no symbols."
}

Write-Host "`n--- run representative one-session Options throughput canary ---"
Write-Host "date:        $Date"
Write-Host "symbols:     $Symbols"
Write-Host "workers:     $Workers"
Write-Host "semantics:   unchanged from v1.0.2"

& $Python `
    -u `
    $Runner `
    --repository-root $Repo `
    --start-date $Date `
    --end-date $Date `
    --symbols $Symbols `
    --workers $Workers

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nThroughput canary completed with an explicit acquisition blocker."
    exit 2
}
if ($Rc -ne 0) {
    throw "Throughput canary failed. Exit code: $Rc"
}
