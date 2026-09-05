param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\diagnose_options_normalization_canary_logical_parity_v1016.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

$Rc = $LASTEXITCODE
if ($Rc -eq 2) {
    Write-Host "`nv1.0.16 stopped on the bounded logical-parity result above; no authority was modified."
    exit 2
}
if ($Rc -ne 0) {
    throw "Normalization canary logical parity v1.0.16 failed. Exit code: $Rc"
}
