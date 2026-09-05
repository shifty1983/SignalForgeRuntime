$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_search_request_mismatch_operand_trace_v1176.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Search-request mismatch operand trace v1.0.176 failed with exit code $LASTEXITCODE"
}
