$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_deleted_stressed_stream_forensic_recovery_v1104.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Deleted stressed-stream artifact forensic recovery v1.0.104 failed with exit code $LASTEXITCODE"
}
