param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\resolve_options_incremental_normalization_binding_v106.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python `
    -u `
    $Runner `
    --repository-root $Repo

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nIncremental normalization binding stopped on the bounded implementation-binding blocker above."
    exit 2
}
if ($Rc -ne 0) {
    throw "Incremental normalization binding v1.0.6 failed. Exit code: $Rc"
}
