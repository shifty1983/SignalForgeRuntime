param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

$RunnerPy = Join-Path $Repo `
    "tools\workflow\options\run_thetadata_quote_greeks_unattended_bulk_v1573d.py"

$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $RunnerPy, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: quote + Greeks unattended bulk v1.5.73d ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_annual_batches_v1572g" -or
                $_.CommandLine -match "prefill_thetadata_quote_greeks_streams_v1573b" -or
                $_.CommandLine -match "prefill_thetadata_quote_greeks_fastpath_repair_v1573c" -or
                $_.CommandLine -match "run_thetadata_quote_greeks_unattended_bulk_v1573d"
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

$LogDir = Join-Path $Repo "artifacts\current_run\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir "thetadata_quote_greeks_unattended_bulk_v1573d.log"

Write-Host "ThetaData writer:       STOPPED"
Write-Host "quote bulk:             c5 / 2 attempts"
Write-Host "Greeks bulk:            c4 / 2 attempts"
Write-Host "repair phases:          SKIPPED"
Write-Host "manual stop point:      NONE"
Write-Host "log:                    $Log"
Write-Host ""
Write-Host "This run can be left unattended."
Write-Host "It will finish quote bulk, automatically continue to Greeks bulk,"
Write-Host "write the unresolved inventory, and stop cleanly."

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $RunnerPy `
    --repository-root $Repo `
    --authority-root $Authority `
    --quote-concurrency 5 `
    --greeks-concurrency 4 `
    --main-attempts 2 2>&1 |
    Tee-Object -FilePath $Log

$ExitCode = $LASTEXITCODE

if ($ExitCode -ne 0) {
    throw "Unattended bulk v1.5.73d stopped with exit code: $ExitCode"
}
