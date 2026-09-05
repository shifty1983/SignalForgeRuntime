$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Builder = Join-Path $PSScriptRoot "build_stage05_construction_preflight_v1070.py"
$Runner = Join-Path $PSScriptRoot "run_stage05_construction_preflight_v1070.py"

& python $Builder --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 Construction preflight v1.0.70 build failed with exit code $LASTEXITCODE"
}

& python $Runner
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 Construction preflight v1.0.70 failed with exit code $LASTEXITCODE"
}
