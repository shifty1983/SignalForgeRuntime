[CmdletBinding()]
param(
    [Parameter(Position=0)]
    [ValidateSet("initialize","start","finish","status","retry")]
    [string]$Action = "start",
    [string]$RepoRoot = "",
    [ValidateRange(1,100)]
    [int]$ContractsPerBatch = 60,
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = Split-Path -Parent $PSScriptRoot
}

$RepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Module = "signalforge.data.held_contract_quantconnect_refresh_operator"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Missing repository Python: $Python"
}

$Arguments = @(
    "-m",
    $Module,
    $Action,
    "--repo-root",
    $RepoRoot,
    "--contracts-per-batch",
    $ContractsPerBatch.ToString()
)

if ($Force) {
    $Arguments += "--force"
}

& $Python @Arguments

if ($LASTEXITCODE -ne 0) {
    throw "Research-only QuantConnect refresh action failed: $Action"
}
