$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Audit = Join-Path $PSScriptRoot "run_clean_old_pipeline_command_chain_v1110.py"

& python $Audit --repo $Repo
if ($LASTEXITCODE -ne 0) {
    throw "Clean old-pipeline command-chain recovery v1.0.110 failed with exit code $LASTEXITCODE"
}
