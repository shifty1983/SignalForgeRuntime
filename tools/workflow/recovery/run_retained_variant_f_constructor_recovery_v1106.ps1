$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_retained_variant_f_constructor_recovery_v1106.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Retained Variant F constructor recovery v1.0.106 failed with exit code $LASTEXITCODE"
}
