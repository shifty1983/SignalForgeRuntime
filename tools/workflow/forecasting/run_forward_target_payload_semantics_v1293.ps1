$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forward_target_payload_semantics_v1293.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "forward-target payload semantics v1.0.293 failed with exit code $LASTEXITCODE"
}
