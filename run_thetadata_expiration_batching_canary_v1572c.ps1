param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [string]$Symbol = "AMLP",
    [string]$StartDate = "2022-03-01",
    [string]$EndDate = "2022-03-11"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Canary = Join-Path $Repo `
    "tools\workflow\options\run_thetadata_expiration_batching_canary_v1572c.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

if (-not (Test-Path $Python)) {
    throw "Repository Python not found: $Python"
}
if (-not (Test-Path $Canary)) {
    throw "Canary runner not found: $Canary"
}
if (-not (Test-Path $Authority)) {
    throw "ThetaData authority root not found: $Authority"
}

Write-Host "`n--- preflight: expiration batching canary v1.5.72c ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "thetadata_option_observation_authority_v1571"
            )
        }
)

if ($Live.Count -gt 0) {
    $Live |
        Select-Object ProcessId, ParentProcessId, Name, CommandLine |
        Format-List

    throw "The v1.5.71 acquisition is still running. Keep it stopped for this bounded canary."
}

Write-Host "v1.5.71 acquisition: STOPPED"
Write-Host "canonical mutation:   NONE"
Write-Host "authority mutation:   NONE"
Write-Host "symbol:               $Symbol"
Write-Host "range:                $StartDate -> $EndDate"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Canary `
    --repository-root $Repo `
    --authority-root $Authority `
    --symbol $Symbol `
    --start-date $StartDate `
    --end-date $EndDate

if ($LASTEXITCODE -ne 0) {
    throw "ThetaData expiration batching canary execution failed. Exit code: $LASTEXITCODE"
}
