$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_current_v21_historical_semantics_cardinality_v1094.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Current v21 historical-semantics cardinality replay v1.0.94 failed with exit code $LASTEXITCODE"
}
