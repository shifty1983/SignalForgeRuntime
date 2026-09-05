$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Builder = Join-Path $PSScriptRoot "build_stage05_construction_preflight_v1074.py"
$Runner = Join-Path $PSScriptRoot "run_stage05_construction_preflight_v1074.py"

& python $Builder --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 Construction preflight v1.0.74 build failed with exit code $LASTEXITCODE"
}

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Stage 05 Construction preflight v1.0.74 runner absent after build: $Runner"
}

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 Construction preflight v1.0.74 failed with exit code $LASTEXITCODE"
}
