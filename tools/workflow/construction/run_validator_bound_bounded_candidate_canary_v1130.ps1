$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_validator_bound_bounded_candidate_canary_v1130.py"

& python $Runner --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Validator-bound bounded candidate canary v1.0.130 failed with exit code $LASTEXITCODE"
}
