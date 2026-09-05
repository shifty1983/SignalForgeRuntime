param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$Workers = 4
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\certify_thetadata_raw_to_normalized_parity_v1577a.py"
$RawAuthority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"
$NormalizedAuthority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_normalized\options_data\thetadata_option_normalized_authority_v1576"

foreach ($Required in @($Python, $Runner, $RawAuthority, $NormalizedAuthority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: FINAL RAW -> NORMALIZED parity certification v1.5.77a ---"
Write-Host "RAW mutation:                NONE"
Write-Host "normalized ledger mutation:  NONE"
Write-Host "workers:                     $Workers"
Write-Host "scope:                       exhaustive physical normalized authority"
Write-Host "green result writes:         OPTION_DATASET_READY_FOR_RESEARCH lock"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Runner `
    --repository-root $Repo `
    --raw-authority-root $RawAuthority `
    --normalized-authority-root $NormalizedAuthority `
    --workers $Workers

$Rc = $LASTEXITCODE

if ($Rc -eq 2) {
    Write-Host "`nFinal parity certification completed with explicit blockers."
    exit 2
}

if ($Rc -ne 0) {
    throw "Final RAW -> NORMALIZED parity certification v1.5.77a failed. Exit code: $Rc"
}
