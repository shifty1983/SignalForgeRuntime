$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_stressed_producer_contract_from_staging_v1108.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stressed producer contract recovery from staging v1.0.108 failed with exit code $LASTEXITCODE"
}
