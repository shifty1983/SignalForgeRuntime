param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo "tools\workflow\state\run_01B2_accept_01B3_v1047.py"

foreach ($Path in @($Python, $Runner)) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Required path missing: $Path"
    }
}

& $Python -u $Runner --repository-root $Repo

if ($LASTEXITCODE -ne 0) {
    throw "01B2 accept + 01B3 Historical Asset Behavior v1.0.47 failed with exit code $LASTEXITCODE"
}
