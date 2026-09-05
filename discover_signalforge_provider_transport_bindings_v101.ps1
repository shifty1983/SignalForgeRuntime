param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\acquisition\discover_provider_transport_bindings_v101.py"

foreach ($Required in @($Python, $Runner)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: provider transport binding discovery v1.0.1 ---"
Write-Host "provider calls:      NONE"
Write-Host "canonical mutation:  NONE"
Write-Host "legacy/artifacts:    EXCLUDED"
Write-Host "purpose:             identify actual provider transports, not downstream consumers"

& $Python `
    -u `
    $Runner `
    --repository-root $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Provider transport discovery failed. Exit code: $LASTEXITCODE"
}
