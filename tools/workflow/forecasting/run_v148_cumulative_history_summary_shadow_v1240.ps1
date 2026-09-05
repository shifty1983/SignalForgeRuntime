$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_cumulative_history_summary_shadow_v1240.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 cumulative history-summary shadow parity v1.0.240 failed with exit code $LASTEXITCODE"
}
