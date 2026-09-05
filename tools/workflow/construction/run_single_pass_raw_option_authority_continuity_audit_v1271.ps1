$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_single_pass_raw_option_authority_continuity_audit_v1271.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo --workers 4
if ($LASTEXITCODE -ne 0) {
    throw "single-pass raw option authority continuity audit v1.0.271 failed with exit code $LASTEXITCODE"
}
