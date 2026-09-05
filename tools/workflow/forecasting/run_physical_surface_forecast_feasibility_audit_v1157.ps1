
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_physical_surface_forecast_feasibility_audit_v1157.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Physical surface Forecast feasibility audit v1.0.157 failed with exit code $LASTEXITCODE"
}
