$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_located_historical_quote_index_inspector_v1211.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Located historical quote index inspector v1.0.211 failed with exit code $LASTEXITCODE"
}
