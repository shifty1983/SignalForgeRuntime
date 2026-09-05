$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_canonical_surface_minimum_replay_scope_binding_v1304.py"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

$Python = if (Test-Path -LiteralPath $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

& $Python -u $Runner --repo $Repo

if ($LASTEXITCODE -ne 0) {
    throw "canonical surface minimum replay-scope binding v1.0.304 failed with exit code $LASTEXITCODE"
}
