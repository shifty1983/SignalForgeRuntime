param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$QuoteConcurrency = 5,
    [int]$GreeksConcurrency = 8
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Prefill = Join-Path $Repo `
    "tools\workflow\options\prefill_thetadata_quote_greeks_streams_v1573b.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Prefill, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: quote + Greeks stream prefill v1.5.73b ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_annual_batches_v1572g" -or
                $_.CommandLine -match "prefill_thetadata_quote_greeks_streams_v1573b"
            ) -and
            $_.ProcessId -ne $PID
        }
)

if ($Live.Count -gt 0) {
    $Live |
        Select-Object ProcessId, ParentProcessId, Name, CommandLine |
        Format-List
    throw "Another ThetaData acquisition/prefill process is still running."
}

Write-Host "ThetaData writer:             STOPPED"
Write-Host "quote requested concurrency:  c$QuoteConcurrency"
Write-Host "Greeks requested concurrency: c$GreeksConcurrency"
Write-Host "final raw mutation:           NONE"
Write-Host "shard completion write:       NONE"
Write-Host ""
Write-Host "Greeks c8 will be re-proven twice before production use."
Write-Host "The first 200 live observations are also a production safety gate."
Write-Host "Any unstable accelerated pilot automatically falls back to c4."

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Prefill `
    --repository-root $Repo `
    --authority-root $Authority `
    --quote-concurrency $QuoteConcurrency `
    --greeks-concurrency $GreeksConcurrency

if ($LASTEXITCODE -ne 0) {
    throw "Quote + Greeks stream prefill v1.5.73b failed. Exit code: $LASTEXITCODE"
}
