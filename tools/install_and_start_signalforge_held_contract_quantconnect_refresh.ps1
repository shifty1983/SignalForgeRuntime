[CmdletBinding()]
param(
    [string]$RepoRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [ValidateRange(1,100)]
    [int]$ContractsPerBatch = 60
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Bootstrap = Join-Path $PSScriptRoot "tools\install_held_contract_quantconnect_refresh.py"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Missing repository Python: $Python"
}

if (-not (Test-Path -LiteralPath $Bootstrap -PathType Leaf)) {
    throw "Missing Python installer: $Bootstrap"
}

& $Python $Bootstrap --repo-root $RepoRoot --contracts-per-batch $ContractsPerBatch

if ($LASTEXITCODE -ne 0) {
    throw "Research-only QuantConnect workflow installation failed."
}
