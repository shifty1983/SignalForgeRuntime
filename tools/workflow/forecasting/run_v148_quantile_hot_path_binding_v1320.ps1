$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_quantile_hot_path_binding_v1320.py"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

$Python = if (Test-Path -LiteralPath $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 quantile hot-path binding v1.0.320 failed with exit code $LASTEXITCODE"
}
