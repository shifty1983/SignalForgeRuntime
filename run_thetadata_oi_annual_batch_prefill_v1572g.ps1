param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$AnnualConcurrency = 4,
    [int]$ResidualQuarterConcurrency = 4,
    [bool]$ResumeAcquisition = $true
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

$Annual = Join-Path $Repo `
    "tools\workflow\options\prefill_thetadata_open_interest_annual_batches_v1572g.py"

$Quarter = Join-Path $Repo `
    "tools\workflow\options\prefill_thetadata_open_interest_quarter_batches_v1572e.py"

$ResumeRunner = Join-Path $Repo `
    "tools\workflow\options\run_full_thetadata_greenfield_authority_v1571c_c4.py"

$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Annual, $Quarter, $ResumeRunner, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: annual OI batch prefill v1.5.72g ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_quarter_batches_v1572e" -or
                $_.CommandLine -match "prefill_thetadata_open_interest_annual_batches_v1572g"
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
Write-Host "annual concurrency:           $AnnualConcurrency"
Write-Host "residual quarter concurrency: $ResidualQuarterConcurrency"
Write-Host "resume acquisition:           $ResumeAcquisition"
Write-Host "final raw mutation by prefill: NONE"

Write-Host "`n--- Stage 1: annual OI batching for full years 2022-2025 ---"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Annual `
    --repository-root $Repo `
    --authority-root $Authority `
    --concurrency $AnnualConcurrency

if ($LASTEXITCODE -ne 0) {
    throw "Annual OI prefill failed. Exit code: $LASTEXITCODE"
}

Write-Host "`n--- Stage 2: residual quarterly OI batching ---"
Write-Host "This catches partial years 2021/2026 and any annual jobs that deferred."

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Quarter `
    --repository-root $Repo `
    --authority-root $Authority `
    --concurrency $ResidualQuarterConcurrency

if ($LASTEXITCODE -ne 0) {
    throw "Residual quarterly OI prefill failed. Exit code: $LASTEXITCODE"
}

if (-not $ResumeAcquisition) {
    Write-Host "`nOI prefill complete. Acquisition resume disabled."
    exit 0
}

Write-Host "`n--- Stage 3: resume v1.5.71c at proven concurrency 4 ---"
Write-Host "OI daily requests already satisfied will be skipped."

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $ResumeRunner `
    --repository-root $Repo `
    --authority-root $Authority

if ($LASTEXITCODE -ne 0) {
    throw "Resumed v1.5.71c acquisition stopped with exit code: $LASTEXITCODE"
}
