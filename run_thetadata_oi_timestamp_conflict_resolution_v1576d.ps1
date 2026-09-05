param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\resolve_thetadata_oi_timestamp_conflicts_v1576d.py"
$RawAuthority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"
$NormalizedAuthority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_normalized\options_data\thetadata_option_normalized_authority_v1576"

foreach ($Required in @($Python, $Runner, $RawAuthority, $NormalizedAuthority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: OI timestamp conflict resolution v1.5.76d ---"
Write-Host "RAW authority mutation:        NONE"
Write-Host "normalized scope:              affected OI ledgers only"
Write-Host "provider calls:                NONE"
Write-Host "policy:                        retain later timestamp"
Write-Host "economic payload requirement:  IDENTICAL"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Runner `
    --repository-root $Repo `
    --raw-authority-root $RawAuthority `
    --normalized-authority-root $NormalizedAuthority

$Rc = $LASTEXITCODE

if ($Rc -eq 2) {
    Write-Host "`nOI timestamp conflict resolution completed with blockers."
    exit 2
}

if ($Rc -ne 0) {
    throw "OI timestamp conflict resolution v1.5.76d failed. Exit code: $Rc"
}
