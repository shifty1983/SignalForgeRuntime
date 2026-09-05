$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_exact_loader_calendar_derivation_v1197.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Exact loader calendar derivation v1.0.197 failed with exit code $LASTEXITCODE"
}
