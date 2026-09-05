param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Repair = Join-Path $Repo "tools\workflow\options\repair_thetadata_quote_residuals_v1574a.py"
$Authority = Join-Path $Repo "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Repair, $Authority)) {
    if (-not (Test-Path $Required)) { throw "Required path missing: $Required" }
}

Write-Host "`n--- preflight: quote residual repair v1.5.74a ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_annual_batches_v1572g" -or
                $_.CommandLine -match "run_thetadata_quote_greeks_unattended_bulk_v1573d" -or
                $_.CommandLine -match "repair_thetadata_quote_residuals_v1574a"
            ) -and
            $_.ProcessId -ne $PID
        }
)
if ($Live.Count -gt 0) {
    $Live | Select-Object ProcessId, ParentProcessId, Name, CommandLine | Format-List
    throw "Another ThetaData acquisition/repair process is still running."
}

Write-Host "ThetaData writer:       STOPPED"
Write-Host "repair pass 1:          c4 / 3 attempts"
Write-Host "repair pass 2:          c1 / 4 attempts"
Write-Host "final raw mutation:     NONE"
Write-Host "shard completion write: NONE"
Write-Host "OI state mutation:      NONE"

& $Python -u -W "ignore::DeprecationWarning" $Repair `
    --repository-root $Repo `
    --authority-root $Authority

if ($LASTEXITCODE -ne 0) {
    throw "Quote residual repair v1.5.74a failed. Exit code: $LASTEXITCODE"
}
