$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_v1333_date_ordered_two_file_stream_adapter_build_recovery_v1392.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Forecast v1333 date-ordered two-file stream adapter build recovery v1.0.392 failed with exit code $LASTEXITCODE"
}
