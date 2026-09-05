param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo "tools\workflow\state\run_01A_accept_01B1_v1045.py"

foreach ($Path in @($Python, $Runner)) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Required path missing: $Path"
    }
}

& $Python -u $Runner --repository-root $Repo

if ($LASTEXITCODE -ne 0) {
    throw "01A accept + 01B1 Asset Behavior v1.0.45 failed with exit code $LASTEXITCODE"
}
