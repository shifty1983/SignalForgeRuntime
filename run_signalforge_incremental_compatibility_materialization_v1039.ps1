param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\source_materialization\materialize_incremental_state_sources_v1039.py"

foreach ($P in @($Python, $Runner)) {
    if (-not (Test-Path -LiteralPath $P -PathType Leaf)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host ""
    Write-Host "00D v1.0.39 stopped on the concrete compatibility-materialization blocker."
    exit 2
}
if ($Rc -ne 0) {
    throw "00D compatibility materialization v1.0.39 failed with exit code $Rc"
}
