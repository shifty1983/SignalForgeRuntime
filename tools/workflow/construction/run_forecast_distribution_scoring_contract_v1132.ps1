$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forecast_distribution_scoring_contract_v1132.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Forecast-distribution candidate-scoring contract design v1.0.132 failed with exit code $LASTEXITCODE"
}
