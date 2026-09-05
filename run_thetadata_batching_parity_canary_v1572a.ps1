param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [string]$Symbol = "AMLP",
    [string]$StartDate = "2022-03-01",
    [string]$EndDate = "2022-03-11",
    [string]$TimeOfDay = "15:45:00.000"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Canary = Join-Path $Repo "tools\workflow\options\run_thetadata_batching_parity_canary_v1572a.py"

if (-not (Test-Path $Python)) { throw "Repository Python not found: $Python" }
if (-not (Test-Path $Canary)) { throw "Canary runner not found: $Canary" }

Write-Host "`n--- preflight: acquisition process must be stopped ---"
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
    $Live | Select-Object ProcessId, ParentProcessId, Name, CommandLine | Format-List
    throw @"
The v1.5.71 acquisition is still running.
Press Ctrl+C once in its PowerShell window, wait for that prompt to return,
then rerun this canary. This prevents the canary from competing for the
ThetaData concurrent-request allowance.
"@
}

Write-Host "acquisition process: STOPPED"
Write-Host "canonical mutation:   NONE"
Write-Host "authority mutation:   NONE"
Write-Host "canary symbol:        $Symbol"
Write-Host "canary range:         $StartDate -> $EndDate"

& $Python -u $Canary `
    --repository-root $Repo `
    --symbol $Symbol `
    --start-date $StartDate `
    --end-date $EndDate `
    --time-of-day $TimeOfDay

if ($LASTEXITCODE -ne 0) {
    throw "ThetaData batching parity canary did not pass. Exit code: $LASTEXITCODE"
}
