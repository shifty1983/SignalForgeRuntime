$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_completed_proxy_exact_consumer_trace_v1249.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 completed-proxy exact consumer trace v1.0.249 failed with exit code $LASTEXITCODE"
}
