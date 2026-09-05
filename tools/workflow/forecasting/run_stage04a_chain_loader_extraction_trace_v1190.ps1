$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_stage04a_chain_loader_extraction_trace_v1190.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 04a chain-loader extraction trace v1.0.190 failed with exit code $LASTEXITCODE"
}
