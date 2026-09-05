$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_old_partition_write_set_preservation_audit_v1370.py"
$Python = Join-Path $Repo ".venv\Scripts\python.exe"
& $Python -u $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) { throw "v1370 old-partition write-set preservation audit failed with exit code $LASTEXITCODE" }
