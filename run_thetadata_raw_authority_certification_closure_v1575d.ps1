param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)
$ErrorActionPreference="Stop"
$Repo=(Resolve-Path $RepositoryRoot).Path
$Python=Join-Path $Repo ".venv\Scripts\python.exe"
$Closure=Join-Path $Repo "tools\workflow\options\close_thetadata_raw_authority_certification_v1575d.py"
$Authority=Join-Path $Repo "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\thetadata_option_observation_authority_v1571"
foreach($P in @($Python,$Closure,$Authority)){if(-not(Test-Path $P)){throw "Required path missing: $P"}}
Write-Host "`n--- preflight: RAW authority certification closure v1.5.75d ---"
Write-Host "authority mutation: NONE"
Write-Host "provider calls:     NONE"
Write-Host "full raw rescan:    NONE"
& $Python -u -W "ignore::DeprecationWarning" $Closure --repository-root $Repo --authority-root $Authority
$Rc=$LASTEXITCODE
if($Rc -eq 2){Write-Host "`nClosure completed with blockers."; exit 2}
if($Rc -ne 0){throw "RAW authority certification closure v1.5.75d failed. Exit code: $Rc"}
