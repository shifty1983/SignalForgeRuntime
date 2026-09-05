param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Repair = Join-Path $Repo `
    "tools\workflow\options\repair_thetadata_quote_expiration_decomposition_v1574c.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Repair, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: quote expiration-decomposition repair v1.5.74c ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_annual_batches_v1572g" -or
                $_.CommandLine -match "repair_thetadata_quote_residuals_v1574a" -or
                $_.CommandLine -match "run_thetadata_quote_expiration_decomposition_canary_v1574b" -or
                $_.CommandLine -match "repair_thetadata_quote_expiration_decomposition_v1574c"
            ) -and
            $_.ProcessId -ne $PID
        }
)

if ($Live.Count -gt 0) {
    $Live |
        Select-Object ProcessId, ParentProcessId, Name, CommandLine |
        Format-List
    throw "Another ThetaData acquisition/repair process is still running."
}

Write-Host "ThetaData writer:          STOPPED"
Write-Host "repair population:         remaining quote residuals only"
Write-Host "request shape:             expiration-specific"
Write-Host "job concurrency:           c4"
Write-Host "existing temp/DB contract: REUSED"
Write-Host "Greeks mutation:           NONE"
Write-Host "OI mutation:               NONE"
Write-Host "final shard mutation:      NONE"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Repair `
    --repository-root $Repo `
    --authority-root $Authority `
    --concurrency 4 `
    --job-attempts 2 `
    --expiration-attempts 3

if ($LASTEXITCODE -ne 0) {
    throw "Quote expiration-decomposition repair v1.5.74c failed. Exit code: $LASTEXITCODE"
}
