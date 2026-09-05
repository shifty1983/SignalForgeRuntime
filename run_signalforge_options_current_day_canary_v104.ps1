param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [Parameter(Mandatory=$true)][string]$Date,
    [string]$Symbol = "SPY",
    [int]$Workers = 1
)
$ErrorActionPreference="Stop"
$Repo=(Resolve-Path $RepositoryRoot).Path
$Python=Join-Path $Repo ".venv\Scripts\python.exe"
$Runner=Join-Path $Repo "tools\workflow\options\acquire_thetadata_incremental_v104.py"
Write-Host "`n--- current-day explicit-expiration Options canary v1.0.4 ---"
Write-Host "date:       $Date"
Write-Host "symbol:     $Symbol"
Write-Host "workers:    $Workers"
Write-Host "force:      FALSE"
& $Python -u $Runner --repository-root $Repo --start-date $Date --end-date $Date --symbols $Symbol --workers $Workers
$Rc=$LASTEXITCODE
if($Rc -eq 2){exit 2}
if($Rc -ne 0){throw "v1.0.4 current-day Options canary failed. Exit code: $Rc"}
