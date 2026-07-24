[CmdletBinding()]
param(
    [string]$RepoRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [ValidateRange(1,16)]
    [int]$Threads = 4,
    [string]$MemoryLimit = "8GB"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Bootstrap = Join-Path $PSScriptRoot `
  "tools\install_and_run_grouped_selected_held_contract_backfill_shadow_outcome_recompute.py"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Missing repository Python: $Python"
}

if (-not (Test-Path -LiteralPath $Bootstrap -PathType Leaf)) {
    throw "Missing Python bootstrap: $Bootstrap"
}

& $Python $Bootstrap `
  --repo-root $RepoRoot `
  --threads $Threads `
  --memory-limit $MemoryLimit

if ($LASTEXITCODE -ne 0) {
    throw "Held-contract shadow outcome recompute failed."
}
