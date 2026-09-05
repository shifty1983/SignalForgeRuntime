$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v1256_corrected_current_scope_date_authority_v1358.py"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

$Python = if (Test-Path -LiteralPath $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "corrected current-scope v1256 date authority v1.0.358 failed with exit code $LASTEXITCODE"
}
