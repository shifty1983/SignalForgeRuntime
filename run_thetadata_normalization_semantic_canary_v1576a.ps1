param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$Workers = 4
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\run_thetadata_normalization_semantic_canary_v1576a.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Runner, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: ThetaData normalization semantic canary v1.5.76a ---"
Write-Host "RAW authority mutation: NONE"
Write-Host "canonical mutation:     NONE"
Write-Host "provider calls:         NONE"
Write-Host "workers:                $Workers"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Runner `
    --repository-root $Repo `
    --authority-root $Authority `
    --workers $Workers

$Rc = $LASTEXITCODE

if ($Rc -eq 2) {
    Write-Host "`nNormalization canary completed with a semantic policy blocker."
    exit 2
}

if ($Rc -ne 0) {
    throw "ThetaData normalization canary v1.5.76a failed. Exit code: $Rc"
}
