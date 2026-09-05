param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [string]$DownloadsRoot = "C:\Users\02011715\Downloads"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\options\locate_thetadata_normalization_builder_v108.py"

foreach ($P in @($Python,$Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

$Args = @(
    "-u",
    $Runner,
    "--repository-root", $Repo
)

if (Test-Path $DownloadsRoot) {
    $Args += @("--downloads-root", (Resolve-Path $DownloadsRoot).Path)
}

& $Python @Args

if ($LASTEXITCODE -ne 0) {
    throw "Normalization builder locator v1.0.8 failed."
}
