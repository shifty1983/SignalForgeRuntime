$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_historical_option_index_current_cardinality_v1090.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical option-index current cardinality replay v1.0.90 failed with exit code $LASTEXITCODE"
}
