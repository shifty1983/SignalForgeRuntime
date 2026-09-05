$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historical_all_rule_current_construction_exact_parity_v1080.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical all-rule -> current Construction exact parity v1.0.80 failed with exit code $LASTEXITCODE"
}
