$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_recursive_raw_option_authority_continuity_audit_v1272.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo --workers 4
if ($LASTEXITCODE -ne 0) {
    throw "recursive raw option authority continuity audit v1.0.272 failed with exit code $LASTEXITCODE"
}
