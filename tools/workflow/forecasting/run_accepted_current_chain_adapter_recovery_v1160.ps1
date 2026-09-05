
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_accepted_current_chain_adapter_recovery_v1160.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Accepted current-chain adapter recovery v1.0.160 failed with exit code $LASTEXITCODE"
}
