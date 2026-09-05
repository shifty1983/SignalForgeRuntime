$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_load_symbols_date_field_repaired_historical_canary_v1185.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "load_symbols date-field-repaired historical canary v1.0.185 failed with exit code $LASTEXITCODE"
}
