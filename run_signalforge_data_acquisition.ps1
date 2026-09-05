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
    "tools\workflow\acquisition\run_signalforge_data_acquisition_v105.py"

$A = @(
    "-u",$Runner,
    "--repository-root",$Repo,
    "--start-date",$StartDate,
    "--end-date",$EndDate,
    "--sources",$Sources,
    "--workers","$Workers"
)
if ($Symbols) { $A += @("--symbols",$Symbols) }
if ($Force) { $A += "--force" }
if ($DryRun) { $A += "--dry-run" }

& $Python @A
$Rc = $LASTEXITCODE
if ($Rc -eq 2) { exit 2 }
if ($Rc -ne 0) {
    throw "SignalForge data acquisition v1.0.5 failed. Exit code: $Rc"
}
