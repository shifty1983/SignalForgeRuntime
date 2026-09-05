
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_search_request_bound_chain_canary_v1172.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical search-request-bound chain canary v1.0.172 failed with exit code $LASTEXITCODE"
}
