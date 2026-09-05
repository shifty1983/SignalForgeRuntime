$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_full_surface_rebuild_source_producer_binding_v1276.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "full physical-surface rebuild source + producer binding v1.0.276 failed with exit code $LASTEXITCODE"
}
