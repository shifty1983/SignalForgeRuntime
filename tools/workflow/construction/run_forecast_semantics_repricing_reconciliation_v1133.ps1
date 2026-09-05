$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_semantics_repricing_reconciliation_v1133.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Forecast semantics + repricing reconciliation v1.0.133 failed with exit code $LASTEXITCODE"
}
