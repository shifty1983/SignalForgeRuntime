$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_quote_offset_drift_reconciliation_v1215.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical quote offset drift reconciliation v1.0.215 failed with exit code $LASTEXITCODE"
}
