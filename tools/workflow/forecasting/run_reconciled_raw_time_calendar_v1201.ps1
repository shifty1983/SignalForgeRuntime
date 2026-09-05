$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_reconciled_raw_time_calendar_v1201.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Reconciled raw-time calendar v1.0.201 failed with exit code $LASTEXITCODE"
}
