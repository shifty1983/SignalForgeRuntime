[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('June27Canary')]
    [string]$Action,
    [string]$FixtureRoot
)

$ErrorActionPreference = 'Stop'
$RepoRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'REPOSITORY_VENV_INTERPRETER_REQUIRED' }
Push-Location $RepoRoot
try {
    $CliArgs = @('-B', '-m', 'tools.workflow.owner_authorization.owner_authorize_v100', '--action', $Action)
    if ($FixtureRoot) { $CliArgs += @('--fixture-root', $FixtureRoot) }
    & $Python @CliArgs
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
