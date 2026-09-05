$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historical_qc_option_universe_contract_v1095.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical QuantConnect option-universe acquisition contract v1.0.95 failed with exit code $LASTEXITCODE"
}
