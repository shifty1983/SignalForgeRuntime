
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_exact_stage04a_producer_disambiguation_v1161.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Exact Stage 04a producer disambiguation v1.0.161 failed with exit code $LASTEXITCODE"
}
