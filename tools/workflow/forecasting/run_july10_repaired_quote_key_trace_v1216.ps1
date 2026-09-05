$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_july10_repaired_quote_key_trace_v1216.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "July 10 repaired quote key trace v1.0.216 failed with exit code $LASTEXITCODE"
}
