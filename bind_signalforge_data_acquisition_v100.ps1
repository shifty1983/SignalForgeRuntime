param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Discover = Join-Path $Repo `
    "tools\workflow\acquisition\discover_existing_acquisition_bindings_v100.py"

foreach ($Required in @($Python, $Discover)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- SignalForge permanent acquisition binding preflight v1.0.0 ---"
Write-Host "provider calls:      NONE"
Write-Host "canonical mutation:  NONE"
Write-Host "scope:               existing repository runner inventory only"

& $Python `
    -u `
    $Discover `
    --repository-root $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Acquisition binding inventory failed. Exit code: $LASTEXITCODE"
}
