param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [Parameter(Mandatory=$true)][string]$StartDate,
    [Parameter(Mandatory=$true)][string]$EndDate,
    [string]$Sources = "fred,market_price,options",
    [string]$Symbols = "",
    [int]$Workers = 4,
    [switch]$Force,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\acquisition\run_signalforge_data_acquisition_v103.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

$Args = @(
    "-u",
    $Runner,
    "--repository-root", $Repo,
    "--start-date", $StartDate,
    "--end-date", $EndDate,
    "--sources", $Sources,
    "--workers", "$Workers"
)
if ($Symbols) { $Args += @("--symbols",$Symbols) }
if ($Force) { $Args += "--force" }
if ($DryRun) { $Args += "--dry-run" }

& $Python @Args
$Rc = $LASTEXITCODE

if ($Rc -eq 2) {
    Write-Host "`nThroughput-instrumented acquisition stopped at an explicit blocker."
    exit 2
}
if ($Rc -ne 0) {
    throw "SignalForge v1.0.3 acquisition failed. Exit code: $Rc"
}
