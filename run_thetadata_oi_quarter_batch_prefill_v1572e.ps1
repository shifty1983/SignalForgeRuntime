param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$Concurrency = 4,
    [bool]$ResumeAcquisition = $true
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Prefill = Join-Path $Repo `
    "tools\workflow\options\prefill_thetadata_open_interest_quarter_batches_v1572e.py"
$ResumeRunner = Join-Path $Repo `
    "tools\workflow\options\run_full_thetadata_greenfield_authority_v1571c_c4.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Prefill, $ResumeRunner, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: ThetaData OI quarterly batch prefill v1.5.72e ---"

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
    throw "ThetaData acquisition/prefill process is already running. Stop it before v1.5.72e."
}

Write-Host "acquisition:             STOPPED"
Write-Host "OI batching proof:       REQUIRED v1.5.72d exact full-quarter parity"
Write-Host "batch concurrency:       $Concurrency"
Write-Host "final raw mutation:      NONE"
Write-Host "shard completion write:  NONE"
Write-Host "resume after prefill:    $ResumeAcquisition"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Prefill `
    --repository-root $Repo `
    --authority-root $Authority `
    --concurrency $Concurrency

if ($LASTEXITCODE -ne 0) {
    throw "ThetaData OI quarter batch prefill failed. Exit code: $LASTEXITCODE"
}

if (-not $ResumeAcquisition) {
    Write-Host "`nOI prefill complete. Acquisition resume was disabled by parameter."
    exit 0
}

Write-Host "`n--- resume v1.5.71c acquisition at proven concurrency 4 ---"
Write-Host "runner:      $ResumeRunner"
Write-Host "authority:   $Authority"
Write-Host "concurrency: 4"
Write-Host "OI behavior: prefilled dates will be skipped by existing resume logic"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $ResumeRunner `
    --repository-root $Repo `
    --authority-root $Authority

if ($LASTEXITCODE -ne 0) {
    throw "Resumed ThetaData v1.5.71c acquisition stopped with exit code: $LASTEXITCODE"
}
