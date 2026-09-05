$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_interpret_recovered_surface_target_lineage_v1144.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Interpret recovered surface target lineage v1.0.144 failed with exit code $LASTEXITCODE"
}
