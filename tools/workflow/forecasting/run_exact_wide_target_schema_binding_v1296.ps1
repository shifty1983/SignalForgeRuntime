$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_exact_wide_target_schema_binding_v1296.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "exact wide target schema binding v1.0.296 failed with exit code $LASTEXITCODE"
}
