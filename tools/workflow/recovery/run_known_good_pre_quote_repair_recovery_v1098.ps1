$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_known_good_pre_quote_repair_recovery_v1098.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Known-good pre-quote-repair recovery audit v1.0.98 failed with exit code $LASTEXITCODE"
}
