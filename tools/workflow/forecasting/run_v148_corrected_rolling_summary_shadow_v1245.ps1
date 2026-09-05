$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_corrected_rolling_summary_shadow_v1245.py"

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "v1.4.8 corrected rolling summary shadow v1.0.245 failed with exit code $LASTEXITCODE"
}
