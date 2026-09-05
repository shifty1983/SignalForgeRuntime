param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$CaseCount = 2
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Canary = Join-Path $Repo `
    "tools\workflow\options\run_thetadata_oi_annual_batching_canary_v1572f.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Canary, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: annual OI batching canary v1.5.72f ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e"
            ) -and
            $_.ProcessId -ne $PID
        }
)

if ($Live.Count -gt 0) {
    $Live |
        Select-Object ProcessId, ParentProcessId, Name, CommandLine |
        Format-List

    throw @"
ThetaData acquisition/OI prefill is still running.
Press Ctrl+C once in that PowerShell window and wait for its prompt to return.
All completed v1.5.72e OI prefills are already persisted and reusable.
"@
}

Write-Host "ThetaData writer process: STOPPED"
Write-Host "authority mutation:       NONE"
Write-Host "state DB mutation:        NONE"
Write-Host "representative cases:     $CaseCount"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Canary `
    --repository-root $Repo `
    --authority-root $Authority `
    --case-count $CaseCount

if ($LASTEXITCODE -ne 0) {
    throw "Annual OI batching parity was not proven. Exit code: $LASTEXITCODE"
}
