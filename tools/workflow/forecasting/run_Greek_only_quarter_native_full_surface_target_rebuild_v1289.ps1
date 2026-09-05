$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_Greek_only_quarter_native_full_surface_target_rebuild_v1289.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo --workers 8
if ($LASTEXITCODE -ne 0) {
    throw "Greek-only quarter-native full physical surface + target rebuild v1.0.289 failed with exit code $LASTEXITCODE"
}
