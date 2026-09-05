$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historical_replay_dte_adapter_parity_v1086.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical replay DTE adapter parity v1.0.86 failed with exit code $LASTEXITCODE"
}
