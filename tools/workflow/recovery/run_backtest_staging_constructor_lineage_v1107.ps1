$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_backtest_staging_constructor_lineage_v1107.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Backtest staging constructor lineage recovery v1.0.107 failed with exit code $LASTEXITCODE"
}
