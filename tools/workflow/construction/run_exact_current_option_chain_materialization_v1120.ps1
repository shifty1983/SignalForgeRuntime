$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_exact_current_option_chain_materialization_v1120.py"

& python $Runner --repo $Repo --workers 8
if ($LASTEXITCODE -ne 0) {
    throw "Exact current option-chain materialization v1.0.120 failed with exit code $LASTEXITCODE"
}
