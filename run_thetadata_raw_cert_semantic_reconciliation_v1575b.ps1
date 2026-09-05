param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)
$ErrorActionPreference = "Stop"
$Repo=(Resolve-Path $RepositoryRoot).Path
$Python=Join-Path $Repo ".venv\Scripts\python.exe"
$Diag=Join-Path $Repo "tools\workflow\options\diagnose_thetadata_raw_cert_semantics_v1575b.py"
$Authority=Join-Path $Repo "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"
foreach($P in @($Python,$Diag,$Authority)){if(-not(Test-Path $P)){throw "Required path missing: $P"}}
Write-Host "`n--- preflight: RAW cert semantic reconciliation v1.5.75b ---"
Write-Host "authority mutation: NONE"
Write-Host "provider calls:     NONE"
Write-Host "full raw rescan:    NONE"
& $Python -u -W "ignore::DeprecationWarning" $Diag --repository-root $Repo --authority-root $Authority
if($LASTEXITCODE -ne 0){throw "v1.5.75b failed. Exit code: $LASTEXITCODE"}
