$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_exact_pre_quote_variant_f_baseline_recovery_v1100.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Exact pre-quote Variant F baseline recovery v1.0.100 failed with exit code $LASTEXITCODE"
}
