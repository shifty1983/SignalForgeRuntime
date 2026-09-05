param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [Parameter(Mandatory=$true)][string]$StartDate,
    [Parameter(Mandatory=$true)][string]$EndDate
)
$ErrorActionPreference="Stop"
& (Join-Path $RepositoryRoot "run_signalforge_data_acquisition.ps1") `
    -RepositoryRoot $RepositoryRoot `
    -StartDate $StartDate `
    -EndDate $EndDate `
    -DryRun
exit $LASTEXITCODE
