param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$Workers = 4
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Cert = Join-Path $Repo `
    "tools\workflow\options\certify_thetadata_raw_authority_v1575c.py"
$Authority = Join-Path $Repo `
    "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"

foreach ($Required in @($Python, $Cert, $Authority)) {
    if (-not (Test-Path $Required)) {
        throw "Required path missing: $Required"
    }
}

Write-Host "`n--- preflight: RAW authority completeness certification v1.5.75c ---"

$Live = @(
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.CommandLine -and
            (
                $_.CommandLine -match "run_full_thetadata_greenfield_authority_v1571c" -or
                $_.CommandLine -match "prefill_thetadata_open_interest" -or
                $_.CommandLine -match "repair_thetadata_quote" -or
                $_.CommandLine -match "certify_thetadata_raw_authority_v1575c"
            ) -and
            $_.ProcessId -ne $PID
        }
)

if ($Live.Count -gt 0) {
    $Live |
        Select-Object ProcessId, ParentProcessId, Name, CommandLine |
        Format-List
    throw "Another ThetaData writer/certification process is still running."
}

Write-Host "ThetaData writer:           STOPPED"
Write-Host "authority mutation:         NONE"
Write-Host "normalization:              NOT STARTED"
Write-Host "raw scanner workers:        $Workers"
Write-Host "certification scope:        FULL historical raw authority"
Write-Host "hard gate:                  normalization blocked unless certification is green"

& $Python `
    -u `
    -W "ignore::DeprecationWarning" `
    $Cert `
    --repository-root $Repo `
    --authority-root $Authority `
    --workers $Workers

$Rc = $LASTEXITCODE

if ($Rc -eq 2) {
    Write-Host "`nCertification completed with blockers. Review the compact output above."
    exit 2
}

if ($Rc -ne 0) {
    throw "RAW authority completeness certification v1.5.75c failed. Exit code: $Rc"
}
