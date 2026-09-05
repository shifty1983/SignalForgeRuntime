param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$CaseCount = 12
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Canary = Join-Path $Repo `
    "tools\workflow\options\run_thetadata_quote_greeks_concurrency_canary_v1573a.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Canary, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: quote + Greeks concurrency canary v1.5.73a ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_annual_batches_v1572g" -or
                $_.CommandLine -match "run_thetadata_quote_greeks_concurrency_canary_v1573a"
            ) -and
            $_.ProcessId -ne $PID
        }
)

if ($Live.Count -gt 0) {
    $Live |
        Select-Object ProcessId, ParentProcessId, Name, CommandLine |
        Format-List

    throw @"
A ThetaData writer/benchmark is still running.
Press Ctrl+C once in that PowerShell window and wait for its prompt.
Completed OI prefills are already persisted and reusable.
"@
}

Write-Host "ThetaData writer process: STOPPED"
Write-Host "authority mutation:       NONE"
Write-Host "state DB mutation:        NONE"
Write-Host "benchmark cases:          $CaseCount"
Write-Host "quote levels:             c4, c5, c6"
Write-Host "Greeks levels:            c4, c6, c8"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Canary `
    --repository-root $Repo `
    --authority-root $Authority `
    --case-count $CaseCount

if ($LASTEXITCODE -ne 0) {
    throw "Quote + Greeks concurrency canary failed. Exit code: $LASTEXITCODE"
}
