[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("prepare", "promote", "status")]
    [string]$Action,

    [string]$StartDate,
    [string]$EndDate,
    [switch]$AllowRevisions,
    [int]$TimeoutSeconds = 60
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (
    Resolve-Path (
        Join-Path $PSScriptRoot ".."
    )
).Path

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (Test-Path -LiteralPath $VenvPython) {
    $Python = (Resolve-Path $VenvPython).Path
}
else {
    $PythonCommand = Get-Command python `
        -CommandType Application `
        -ErrorAction Stop |
        Select-Object -First 1

    $Python = $PythonCommand.Source
}

$env:PYTHONPATH = Join-Path $RepoRoot "src"

$Arguments = @(
    "-m",
    "signalforge.data.fred_regime_refresh_cli",
    $Action
)

if ($Action -eq "prepare") {
    if (-not [string]::IsNullOrWhiteSpace($StartDate)) {
        $Arguments += @(
            "--start-date",
            $StartDate
        )
    }

    if (-not [string]::IsNullOrWhiteSpace($EndDate)) {
        $Arguments += @(
            "--end-date",
            $EndDate
        )
    }

    if ($AllowRevisions) {
        $Arguments += "--allow-revisions"
    }

    $Arguments += @(
        "--timeout-seconds",
        [string]$TimeoutSeconds
    )
}

Push-Location $RepoRoot

try {
    & $Python @Arguments
    $ExitCode = $LASTEXITCODE
}
finally {
    Pop-Location
}

Write-Host ""
Write-Host "exit_code:" $ExitCode

if ($ExitCode -ne 0) {
    throw (
        "FRED regime refresh action failed: " +
        $Action
    )
}

Write-Host ""
Write-Host "FRED regime refresh action completed."
