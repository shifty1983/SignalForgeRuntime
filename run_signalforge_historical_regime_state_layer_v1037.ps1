param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo "tools\workflow\state\run_historical_regime_state_layer_v1037.py"

foreach ($P in @($Python, $Runner)) {
    if (-not (Test-Path -LiteralPath $P -PathType Leaf)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host ""
    Write-Host "Historical Regime State v1.0.37 stopped on the concrete reported blocker."
    exit 2
}
if ($Rc -ne 0) {
    throw "Historical Regime State v1.0.37 failed with exit code $Rc"
}
