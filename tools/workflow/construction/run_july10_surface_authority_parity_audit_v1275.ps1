$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_july10_surface_authority_parity_audit_v1275.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "July10 surface authority parity audit v1.0.275 failed with exit code $LASTEXITCODE"
}
