$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_direct_q3_option_source_continuity_audit_v1274.py"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing Python runner: $Runner"
}

& python -u $Runner --repo $Repo --workers 4
if ($LASTEXITCODE -ne 0) {
    throw "direct Q3 physical option source continuity audit v1.0.274 failed with exit code $LASTEXITCODE"
}
