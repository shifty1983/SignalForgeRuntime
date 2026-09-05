$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_loader_oracle_calendar_v1208.py"

& python $Runner --repo $Repo --workers 8
if ($LASTEXITCODE -ne 0) {
    throw "Loader-oracle observation calendar v1.0.208 failed with exit code $LASTEXITCODE"
}
