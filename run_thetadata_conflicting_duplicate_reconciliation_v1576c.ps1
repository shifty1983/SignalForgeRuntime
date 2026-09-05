param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [int]$SamplePerStream = 20
)
$ErrorActionPreference="Stop"
$Repo=(Resolve-Path $RepositoryRoot).Path
$Python=Join-Path $Repo ".venv\Scripts\python.exe"
$Runner=Join-Path $Repo "tools\workflow\options\reconcile_thetadata_conflicting_duplicates_v1576c.py"
$Authority=Join-Path $Repo "data\canonical\signalforge_pipeline\00_qc_source_root\source_normalized\options_data\thetadata_option_normalized_authority_v1576"
foreach($P in @($Python,$Runner,$Authority)){if(-not(Test-Path $P)){throw "Required path missing: $P"}}
Write-Host "`n--- preflight: conflicting duplicate reconciliation v1.5.76c ---"
Write-Host "authority mutation: NONE"
Write-Host "provider calls:     NONE"
Write-Host "scope:              existing conflict ledgers only"
& $Python -u -W "ignore::DeprecationWarning" $Runner --repository-root $Repo --normalized-authority-root $Authority --sample-per-stream $SamplePerStream
$Rc=$LASTEXITCODE
if($Rc -eq 2){Write-Host "`nConflict reconciliation completed with explicit blockers."; exit 2}
if($Rc -ne 0){throw "v1.5.76c failed. Exit code: $Rc"}
