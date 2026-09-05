param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$Workers = 4
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\build_thetadata_full_normalized_authority_v1576b.py"
$RawAuthority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"
$NormalizedAuthority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_normalized\options_data\thetadata_option_normalized_authority_v1576"

foreach ($Required in @($Python, $Runner, $RawAuthority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: full ThetaData normalized authority v1.5.76b ---"
Write-Host "RAW authority:          $RawAuthority"
Write-Host "normalized authority:   $NormalizedAuthority"
Write-Host "RAW mutation:           NONE"
Write-Host "resume:                 ENABLED"
Write-Host "workers:                $Workers"
Write-Host "conflicting duplicates: HARD GATE"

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
    Write-Host "`nFull normalization completed or partially completed with explicit blockers."
    exit 2
}

if ($Rc -ne 0) {
    throw "Full ThetaData normalization v1.5.76b failed. Exit code: $Rc"
}
