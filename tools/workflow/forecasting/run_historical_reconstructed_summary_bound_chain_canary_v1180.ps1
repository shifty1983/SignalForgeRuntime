$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_reconstructed_summary_bound_chain_canary_v1180.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical reconstructed-summary-bound chain canary v1.0.180 failed with exit code $LASTEXITCODE"
}
