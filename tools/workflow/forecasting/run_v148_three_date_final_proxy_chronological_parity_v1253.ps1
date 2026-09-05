$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_three_date_final_proxy_chronological_parity_v1253.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 three-date final-proxy chronological parity v1.0.253 failed with exit code $LASTEXITCODE"
}
