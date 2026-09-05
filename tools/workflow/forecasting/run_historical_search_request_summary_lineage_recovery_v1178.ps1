$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_search_request_summary_lineage_recovery_v1178.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical search-request summary lineage recovery v1.0.178 failed with exit code $LASTEXITCODE"
}
