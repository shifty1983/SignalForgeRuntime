$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_grammar_aware_bounded_topology_v1128.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Grammar-aware bounded Construction topology v1.0.128 failed with exit code $LASTEXITCODE"
}
