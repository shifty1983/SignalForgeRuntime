param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\maintenance\resume_historical_rebuild_v1033.py"

foreach ($P in @($Python, $Runner)) {
    if (-not (Test-Path $P)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo

if ($LASTEXITCODE -eq 2) {
    Write-Host "`nv1.0.33 did not advance the historical tracker because accepted data closure or existing materialization interfaces were missing."
    exit 2
}
if ($LASTEXITCODE -ne 0) {
    throw "Historical rebuild resume v1.0.33 failed. Exit code: $LASTEXITCODE"
}
