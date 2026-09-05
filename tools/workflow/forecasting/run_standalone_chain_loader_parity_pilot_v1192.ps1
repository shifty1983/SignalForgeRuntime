$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_standalone_chain_loader_parity_pilot_v1192.py"

& python $Runner --repo $Repo --workers 8
if ($LASTEXITCODE -ne 0) {
    throw "Standalone chain-loader parity pilot v1.0.192 failed with exit code $LASTEXITCODE"
}
