$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_corrected_completion_reconciliation_v1369.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
& $Python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) { throw "v1369 corrected completion reconciliation failed with exit code $LASTEXITCODE" }
