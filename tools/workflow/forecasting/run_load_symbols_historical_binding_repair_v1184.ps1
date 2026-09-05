$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_load_symbols_historical_binding_repair_v1184.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "load_symbols historical binding repair v1.0.184 failed with exit code $LASTEXITCODE"
}
