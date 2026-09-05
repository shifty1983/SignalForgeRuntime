$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_market_anchored_repricing_canary_v1137.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Market-anchored repricing canary v1.0.137 failed with exit code $LASTEXITCODE"
}
