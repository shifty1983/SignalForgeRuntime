$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_raw_option_chain_continuity_reconciliation_v1270.py"

& python -u $Runner --repo $Repo --workers 8
if ($LASTEXITCODE -ne 0) {
    throw "raw option-chain continuity reconciliation v1.0.270 failed with exit code $LASTEXITCODE"
}
