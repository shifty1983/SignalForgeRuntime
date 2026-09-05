param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\resolve_options_incremental_normalization_binding_v107.py"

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
    Write-Host "`nv1.0.7 stopped only on the bounded frozen-implementation binding shown above."
    exit 2
}
if ($Rc -ne 0) {
    throw "Options incremental normalization binding v1.0.7 failed. Exit code: $Rc"
}
