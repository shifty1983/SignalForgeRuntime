$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Source = Join-Path $Repo "artifacts\current_run\00_sources\market_price\signalforge_qc_replay_market_price_behavior_input.json"
$Output = Join-Path $Repo "artifacts\current_run\01_state\asset_behavior"
$Validator = Join-Path $Repo "tools\workflow\validate_current_asset_behavior.py"

if (-not (Test-Path $Source)) {
    throw "Missing staged market-price source: $Source"
}
if (-not (Test-Path $Validator)) {
    throw "Missing validator: $Validator"
}

New-Item -ItemType Directory -Force -Path $Output | Out-Null

# Keep this directory current-only. Remove only generated files for this stage.
Get-ChildItem $Output -File -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match "^signalforge_asset_behavior_from_market_price_history" -or
        $_.Name -eq "refresh_summary.json"
    } |
    Remove-Item -Force

Push-Location $Repo
try {
    Write-Host "`n--- refresh current-run Asset Behavior v1.0.0 ---"
    Write-Host "source: $Source"
    Write-Host "output: $Output"
    Write-Host "engine: signalforge.engines.behavior.market_price_behavior_cli"
    Write-Host "short window: 20"
    Write-Host "long window:  50"
    Write-Host "annualization: 252"

    & .\.venv\Scripts\python.exe -m signalforge.engines.behavior.market_price_behavior_cli `
        --source $Source `
        --output-dir $Output `
        --short-window 20 `
        --long-window 50 `
        --annualization-factor 252

    if ($LASTEXITCODE -ne 0) {
        throw "Market Price -> Asset Behavior engine failed."
    }

    & .\.venv\Scripts\python.exe $Validator

    if ($LASTEXITCODE -ne 0) {
        throw "Asset Behavior validation failed explicit gates."
    }
}
finally {
    Pop-Location
}
