$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_physical_surface_target_workflow_closure_v1315.py"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

$Python = if (Test-Path -LiteralPath $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

$OldLocation = Get-Location

try {
    Set-Location -LiteralPath $Repo

    & $Python -u $Runner --repo $Repo

    if ($LASTEXITCODE -ne 0) {
        throw "Forecast physical-surface/target workflow closure v1.0.315 failed with exit code $LASTEXITCODE"
    }
}
finally {
    Set-Location -LiteralPath $OldLocation
}
