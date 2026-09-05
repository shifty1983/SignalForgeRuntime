param(
    [string]$RepositoryRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path $RepositoryRoot).Path
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
$Runner = Join-Path $Repo `
    "tools\workflow\maintenance\rebaseline_workflow_tracker_v1044.py"

foreach ($P in @($Python, $Runner)) {
    if (-not (Test-Path -LiteralPath $P -PathType Leaf)) {
        throw "Required path missing: $P"
    }
}

& $Python -u $Runner --repository-root $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Workflow tracker rebaseline v1.0.44 failed with exit code $LASTEXITCODE"
}
