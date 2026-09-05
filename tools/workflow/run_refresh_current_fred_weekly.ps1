$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$Runner = Join-Path $Repo "tools\workflow\refresh_current_fred_weekly_v1511.py"

if (-not (Test-Path $Runner)) {
    throw "Missing runner: $Runner"
}

$Fred = Join-Path $Repo "artifacts\current_run\00_sources\fred\signalforge_fred_regime_pipeline.json"
$Market = Join-Path $Repo "artifacts\current_run\00_sources\market_price\signalforge_qc_replay_market_price_behavior_input.json"
$Baseline = Join-Path $Repo "artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl"

foreach ($Path in @($Fred, $Market, $Baseline)) {
    if (-not (Test-Path $Path)) {
        throw "Required current-run file missing: $Path"
    }
}

Push-Location $Repo
try {
    Write-Host "`n--- refresh current-run FRED Weekly regime history v1.0.4 ---"
    Write-Host "policy: full current-vintage historical rebaseline"
    Write-Host "point-in-time source slice: source_rows[: matched_index + 1]"
    Write-Host "feature mapping: latest_weekly_overlay_row + source_series_values"
    Write-Host "historical parity: diagnostic only"

    & .\.venv\Scripts\python.exe $Runner `
        --repo $Repo `
        --target-date 2026-08-24

    if ($LASTEXITCODE -ne 0) {
        throw "FRED Weekly full rebaseline failed explicit structural gates. Existing file was preserved."
    }

    Write-Host "`nFRED Weekly full current-vintage rebaseline completed."
}
finally {
    Pop-Location
}
