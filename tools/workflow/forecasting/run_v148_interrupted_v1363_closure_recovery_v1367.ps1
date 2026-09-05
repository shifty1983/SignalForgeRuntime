$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_interrupted_v1363_closure_recovery_v1367.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
& $Python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) { throw "v1367 interrupted v1363 closure recovery failed with exit code $LASTEXITCODE" }
