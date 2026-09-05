$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_search_request_summary_bound_chain_canary_v1177.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical search-request-summary-bound chain canary v1.0.177 failed with exit code $LASTEXITCODE"
}
