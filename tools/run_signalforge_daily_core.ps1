[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet("prepare", "run", "status")]
    [string]$Action = "status",

    [string]$DecisionDate,
    [string]$Config = "config\daily_core_decision_v2.json",
    [string]$RegimeSource,
    [string]$AssetBehaviorSource,
    [string]$OptionContractFeatures,
    [string]$ExpectancyTrainingRows,
    [string]$AccountState,
    [string]$UniverseConfig,
    [string]$BaseStrategyMap,
    [string]$MarketPriceRows,
    [string]$StrategyPolicy
)

$ErrorActionPreference = "Stop"

$RepositoryRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $RepositoryRoot

$SourceRoot = (Resolve-Path "src").Path
$PathSeparator = [IO.Path]::PathSeparator
$ExistingPythonPath = @(
    $env:PYTHONPATH -split [regex]::Escape($PathSeparator) |
    Where-Object { $_ }
)

if ($ExistingPythonPath -notcontains $SourceRoot) {
    $env:PYTHONPATH = @(
        $SourceRoot
        $ExistingPythonPath
    ) -join $PathSeparator
}

$CliArguments = @(
    "-m",
    "signalforge.workflows.daily_core_decision_cli",
    $Action,
    "--config",
    $Config
)

if ($Action -ne "status") {
    if (-not $DecisionDate) {
        throw "DecisionDate is required for prepare and run."
    }

    $CliArguments += @(
        "--decision-date",
        $DecisionDate
    )

    $OptionalArguments = [ordered]@{
        "--regime-source" = $RegimeSource
        "--asset-behavior-source" = $AssetBehaviorSource
        "--option-contract-features" = $OptionContractFeatures
        "--expectancy-training-rows" = $ExpectancyTrainingRows
        "--account-state" = $AccountState
        "--universe-config" = $UniverseConfig
        "--base-strategy-map" = $BaseStrategyMap
        "--market-price-rows" = $MarketPriceRows
        "--strategy-policy" = $StrategyPolicy
    }

    foreach ($Entry in $OptionalArguments.GetEnumerator()) {
        if ($Entry.Value) {
            $CliArguments += @(
                $Entry.Key,
                [string]$Entry.Value
            )
        }
    }
}

Write-Host ""
Write-Host "--- SignalForge daily core decision $Action ---"

& python @CliArguments
$ExitCode = $LASTEXITCODE

Write-Host ""
Write-Host "exit_code:" $ExitCode

if ($ExitCode -ne 0) {
    throw "SignalForge daily core decision action failed: $Action"
}

Write-Host ""
Write-Host "SignalForge daily core decision action completed."
