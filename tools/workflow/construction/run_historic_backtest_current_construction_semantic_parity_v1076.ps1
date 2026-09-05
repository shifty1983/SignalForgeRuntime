$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historic_backtest_current_construction_semantic_parity_v1076.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historic backtest -> current Construction semantic parity v1.0.76 failed with exit code $LASTEXITCODE"
}
