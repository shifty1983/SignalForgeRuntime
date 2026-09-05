param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$QuoteConcurrency = 5,
    [int]$GreeksConcurrency = 4,
    [int]$MainAttempts = 2,
    [int]$RepairConcurrency = 2,
    [int]$RepairAttempts = 10
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

$Prefill = Join-Path $Repo `
    "tools\workflow\options\prefill_thetadata_quote_greeks_fastpath_repair_v1573c.py"

$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Prefill, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: quote + Greeks fast-path/repair v1.5.73c ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_annual_batches_v1572g" -or
                $_.CommandLine -match "prefill_thetadata_quote_greeks_streams_v1573b" -or
                $_.CommandLine -match "prefill_thetadata_quote_greeks_fastpath_repair_v1573c"
            ) -and
            $_.ProcessId -ne $PID
        }
)

if ($Live.Count -gt 0) {
    $Live |
        Select-Object ProcessId, ParentProcessId, Name, CommandLine |
        Format-List

    throw @"
Another ThetaData acquisition/prefill process is still running.
Press Ctrl+C once in that window and wait for the PowerShell prompt.
All completed request-state/temp-file work is already persisted and reusable.
"@
}

Write-Host "ThetaData writer:       STOPPED"
Write-Host "quote fast path:        c$QuoteConcurrency"
Write-Host "Greeks fast path:       c$GreeksConcurrency"
Write-Host "main retry budget:      $MainAttempts attempts"
Write-Host "repair queue:           c$RepairConcurrency / $RepairAttempts attempts"
Write-Host "final raw mutation:     NONE"
Write-Host "shard completion write: NONE"
Write-Host ""
Write-Host "Hard provider dates are fast-deferred from the main queue,"
Write-Host "then retried only after the bulk stream has finished."

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Prefill `
    --repository-root $Repo `
    --authority-root $Authority `
    --quote-concurrency $QuoteConcurrency `
    --greeks-concurrency $GreeksConcurrency `
    --main-attempts $MainAttempts `
    --repair-concurrency $RepairConcurrency `
    --repair-attempts $RepairAttempts

if ($LASTEXITCODE -ne 0) {
    throw "Quote + Greeks v1.5.73c stopped with exit code: $LASTEXITCODE"
}
