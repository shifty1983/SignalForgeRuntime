$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_load_symbols_population_source_trace_v1183.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "load_symbols population source trace v1.0.183 failed with exit code $LASTEXITCODE"
}
