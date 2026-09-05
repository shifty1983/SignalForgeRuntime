$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_forward_target_exact_key_binding_v1294.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "forward-target exact-key binding v1.0.294 failed with exit code $LASTEXITCODE"
}
