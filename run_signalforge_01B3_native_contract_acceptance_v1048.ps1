param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo "tools\workflow\state\accept_01B3_native_contract_v1048.py"

foreach ($Path in @($Python, $Runner)) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Required path missing: $Path"
    }
}

& $Python -u $Runner --repository-root $Repo

if ($LASTEXITCODE -ne 0) {
    throw "01B3 native-contract acceptance v1.0.48 failed with exit code $LASTEXITCODE"
}
