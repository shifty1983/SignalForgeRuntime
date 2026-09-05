$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_market_anchored_repricing_input_adapter_repair_v1138.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Market-anchored repricing input-adapter repair v1.0.138 failed with exit code $LASTEXITCODE"
}
