param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Restore = Join-Path $Repo `
    "tools\workflow\options\restore_thetadata_greeks_residuals_v1574d.py"
$QuoteRepair = Join-Path $Repo `
    "run_thetadata_quote_expiration_decomposition_repair_v1574c.ps1"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Restore, $QuoteRepair, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: last-shard input restore v1.5.74d ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest" -or
                $_.CommandLine -match "repair_thetadata_quote_expiration_decomposition" -or
                $_.CommandLine -match "restore_thetadata_greeks_residuals_v1574d"
            ) -and
            $_.ProcessId -ne $PID
        }
)

if ($Live.Count -gt 0) {
    $Live | Select-Object ProcessId, ParentProcessId, Name, CommandLine | Format-List
    throw "Another ThetaData acquisition/repair process is still running."
}

Write-Host "ThetaData writer:       STOPPED"
Write-Host "stage 1:                restore deleted Greeks temps at c4"
Write-Host "stage 2:                reuse proven v1.5.74c quote decomposition"
Write-Host "OI mutation:            NONE"
Write-Host "final shard mutation:   NONE"

Write-Host "`n--- Stage 1: restore Greeks residual inputs ---"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Restore `
    --repository-root $Repo `
    --authority-root $Authority

if ($LASTEXITCODE -ne 0) {
    throw "Greeks residual restore v1.5.74d failed. Exit code: $LASTEXITCODE"
}

Write-Host "`n--- Stage 2: restore quote residual inputs with proven expiration decomposition ---"

& $QuoteRepair `
    -RepositoryRoot $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Quote expiration-decomposition restore failed. Exit code: $LASTEXITCODE"
}

Write-Host "`nLAST-SHARD INPUT RESTORE COMPLETE."
Write-Host "Next gate: rerun v1.5.72g wrapper so v1.5.71 finalizes ACWX_2022Q4."
