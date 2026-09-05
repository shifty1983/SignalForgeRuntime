param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$ResidualCaseCount = 5,
    [int]$ControlCaseCount = 2
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

$Canary = Join-Path $Repo `
    "tools\workflow\options\run_thetadata_quote_expiration_decomposition_canary_v1574b.py"

$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Canary, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: quote expiration-decomposition canary v1.5.74b ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_annual_batches_v1572g" -or
                $_.CommandLine -match "repair_thetadata_quote_residuals_v1574a" -or
                $_.CommandLine -match "run_thetadata_quote_expiration_decomposition_canary_v1574b"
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

Write-Host "ThetaData writer:        STOPPED"
Write-Host "residual cases:          $ResidualCaseCount"
Write-Host "healthy controls:        $ControlCaseCount"
Write-Host "request shape:           expiration-specific"
Write-Host "strike/right:            * / both"
Write-Host "authority mutation:      NONE"
Write-Host "state DB mutation:       NONE"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Canary `
    --repository-root $Repo `
    --authority-root $Authority `
    --residual-case-count $ResidualCaseCount `
    --control-case-count $ControlCaseCount `
    --max-attempts-per-expiration 3

if ($LASTEXITCODE -ne 0) {
    throw "Quote expiration-decomposition canary v1.5.74b failed. Exit code: $LASTEXITCODE"
}
