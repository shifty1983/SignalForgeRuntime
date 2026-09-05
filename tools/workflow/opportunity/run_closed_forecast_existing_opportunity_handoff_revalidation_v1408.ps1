$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_closed_forecast_existing_opportunity_handoff_revalidation_v1408.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "Closed Forecast -> existing Opportunity handoff revalidation v1.0.408 failed with exit code $LASTEXITCODE"
}
