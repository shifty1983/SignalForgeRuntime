$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_historical_stage8_option_input_git_lineage_v1093.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Historical Stage 8 option-input Git lineage audit v1.0.93 failed with exit code $LASTEXITCODE"
}
