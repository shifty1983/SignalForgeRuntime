$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_r5_recovered_320_key_trace_v1217.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "R5 recovered-320 key trace v1.0.217 failed with exit code $LASTEXITCODE"
}
