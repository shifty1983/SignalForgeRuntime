$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path

$V1070Builder = Join-Path $PSScriptRoot "build_stage05_construction_preflight_v1070.py"
$V1070Runner  = Join-Path $PSScriptRoot "run_stage05_construction_preflight_v1070.py"

if (-not (Test-Path -LiteralPath $V1070Builder)) {
    throw "Required v1.0.70 builder absent: $V1070Builder"
}

& python $V1070Builder --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 Construction preflight v1.0.71 build step failed with exit code $LASTEXITCODE"
}

if (-not (Test-Path -LiteralPath $V1070Runner)) {
    throw "Expected v1.0.70 runner absent after build: $V1070Runner"
}

& python $V1070Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stage 05 Construction preflight v1.0.71 failed with exit code $LASTEXITCODE"
}
