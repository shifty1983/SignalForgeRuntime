
$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_exact_option_authority_mapping_recovery_v1159.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Exact option-authority mapping recovery v1.0.159 failed with exit code $LASTEXITCODE"
}
