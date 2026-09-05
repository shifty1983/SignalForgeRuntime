param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\lock_options_incremental_normalization_exact_binding_v1010.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nExact normalization binding stopped only on the reported bounded blocker."
    exit 2
}
if ($Rc -ne 0) {
    throw "Exact normalization binding v1.0.10 failed. Exit code: $Rc"
}
