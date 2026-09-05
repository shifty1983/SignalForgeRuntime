$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_stressed_stream_baseline_reconstruction_v1101.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Stressed-stream baseline implementation reconstruction v1.0.101 failed with exit code $LASTEXITCODE"
}
