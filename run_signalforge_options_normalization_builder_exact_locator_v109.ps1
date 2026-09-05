param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [string]$DownloadsRoot = "C:\Users\02011715\Downloads"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\locate_thetadata_normalization_builder_exact_v109.py"

$A = @("-u", $Runner, "--repository-root", $Repo)
if (Test-Path $DownloadsRoot) {
    $A += @("--downloads-root", (Resolve-Path $DownloadsRoot).Path)
}

& $Python @A
if ($LASTEXITCODE -ne 0) {
    throw "Exact normalization builder locator v1.0.9 failed."
}
