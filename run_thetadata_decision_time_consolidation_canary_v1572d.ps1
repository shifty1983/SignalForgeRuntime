param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [string]$Symbol = "AMLP",
    [string]$Date = "2022-03-08",
    [int]$OiYear = 2022,
    [int]$OiQuarter = 1
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Canary = Join-Path $Repo `
    "tools\workflow\options\run_thetadata_decision_time_consolidation_canary_v1572d.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

if (-not (Test-Path $Python)) { throw "Python missing: $Python" }
if (-not (Test-Path $Canary)) { throw "Canary missing: $Canary" }
if (-not (Test-Path $Authority)) { throw "Authority missing: $Authority" }

Write-Host "`n--- preflight: decision-time consolidation canary v1.5.72d ---"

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
    throw "v1.5.71 acquisition is still running. Keep it stopped during this bounded canary."
}

Write-Host "acquisition:          STOPPED"
Write-Host "canonical mutation:   NONE"
Write-Host "authority mutation:   NONE"
Write-Host "symbol/date:          $Symbol / $Date"
Write-Host "OI quarter:           $OiYear Q$OiQuarter"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Canary `
    --repository-root $Repo `
    --authority-root $Authority `
    --symbol $Symbol `
    --date $Date `
    --oi-year $OiYear `
    --oi-quarter $OiQuarter

if ($LASTEXITCODE -ne 0) {
    throw "ThetaData decision-time consolidation canary failed. Exit code: $LASTEXITCODE"
}
