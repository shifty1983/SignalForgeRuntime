$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_date_native_dte_reconciliation_v1290.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo --workers 8
if ($LASTEXITCODE -ne 0) {
    throw "date-native DTE reconciliation v1.0.290 failed with exit code $LASTEXITCODE"
}
