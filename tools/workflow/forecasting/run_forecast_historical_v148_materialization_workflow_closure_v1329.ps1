$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_historical_v148_materialization_workflow_closure_v1329.py"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

$Python = if (Test-Path -LiteralPath $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Forecast historical v1.4.8 materialization workflow closure v1.0.329 failed with exit code $LASTEXITCODE"
}
