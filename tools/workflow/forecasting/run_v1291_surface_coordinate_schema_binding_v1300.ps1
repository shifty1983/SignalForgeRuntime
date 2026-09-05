$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v1291_surface_coordinate_schema_binding_v1300.py"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

$Python = if (Test-Path -LiteralPath $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "v1291 surface-coordinate schema binding v1.0.300 failed with exit code $LASTEXITCODE"
}
