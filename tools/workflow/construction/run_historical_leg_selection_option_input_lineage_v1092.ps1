$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historical_leg_selection_option_input_lineage_v1092.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical leg-selection option-input lineage audit v1.0.92 failed with exit code $LASTEXITCODE"
}
