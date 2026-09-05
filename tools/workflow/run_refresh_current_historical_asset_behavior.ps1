$ErrorActionPreference = "Stop"

$Repo="C:\Users\02011715\Documents\SignalForgeRuntime"
$Python=Join-Path $Repo ".venv\Scripts\python.exe"
$MapBuilder=Join-Path $Repo "tools\workflow\build_current_full_calendar_regime_date_map.py"
$Validator=Join-Path $Repo "tools\workflow\validate_current_historical_asset_behavior.py"
$FredWeekly=Join-Path $Repo "artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl"
$Market=Join-Path $Repo "artifacts\current_run\00_sources\market_price\signalforge_qc_replay_market_price_behavior_input.json"
$MapDir=Join-Path $Repo "artifacts\current_run\01_state\regime_date_map"
$Map=Join-Path $MapDir "signalforge_historical_regime_date_map.json"

$AssetDir=Join-Path $Repo "artifacts\current_run\01_state\asset_behavior\historical"
$RegimeDir=Join-Path $Repo "artifacts\current_run\01_state\regime_history"
$OptionDir=Join-Path $Repo "artifacts\current_run\01_state\option_state\historical"
$SummaryDir=Join-Path $Repo "artifacts\current_run\01_state\historical_behavior"
$Stage=Join-Path $Repo "artifacts\current_run\_staging\historical_behavior_normalizer"

foreach($p in @($Python,$MapBuilder,$Validator,$FredWeekly,$Market)){if(-not(Test-Path $p)){throw "Missing: $p"}}
foreach($d in @($MapDir,$AssetDir,$RegimeDir,$OptionDir,$SummaryDir)){New-Item -ItemType Directory -Force $d|Out-Null}
if(Test-Path $Stage){Remove-Item $Stage -Recurse -Force}
New-Item -ItemType Directory -Force $Stage|Out-Null

Push-Location $Repo
try{
    Write-Host "`n--- build full-calendar regime date map ---"
    Get-ChildItem $MapDir -File -ErrorAction SilentlyContinue|Remove-Item -Force
    & $Python $MapBuilder --repo $Repo --start-date 2021-06-01 --end-date 2026-08-24 --max-macro-lookback-months 18 --periods 1 --weekly-lookback-days 7
    if($LASTEXITCODE -ne 0){throw "Regime date map failed."}

    Write-Host "`n--- run bundled historical normalizer in temporary staging ---"
    & $Python -m signalforge.backtesting.historical_behavior_row_normalizer_cli `
      --regime-date-map $Map `
      --market-price-input $Market `
      --start-date 2021-06-01 `
      --end-date 2026-08-24 `
      --output-dir $Stage `
      --short-window 20 `
      --long-window 50
    if($LASTEXITCODE -ne 0){throw "Historical normalizer failed."}

    $A=Join-Path $Stage "signalforge_historical_asset_behavior_rows.jsonl"
    $O=Join-Path $Stage "signalforge_historical_option_behavior_rows.jsonl"
    $R=Join-Path $Stage "signalforge_historical_regime_rows.jsonl"
    $S=Join-Path $Stage "signalforge_historical_behavior_rows_summary.json"
    foreach($p in @($A,$O,$R,$S)){if(-not(Test-Path $p)){throw "Missing bundle output: $p"}}

    Write-Host "`n--- route bundle into semantic State folders ---"
    $AO=Join-Path $AssetDir "signalforge_historical_asset_behavior_rows.jsonl"
    $RO=Join-Path $RegimeDir "signalforge_historical_regime_rows.jsonl"
    $OO=Join-Path $OptionDir "signalforge_historical_option_behavior_rows.jsonl"
    $SO=Join-Path $SummaryDir "signalforge_historical_behavior_rows_summary.json"
    foreach($p in @($AO,$RO,$OO,$SO)){if(Test-Path $p){Remove-Item $p -Force}}

    Move-Item $A $AO
    Move-Item $R $RO
    Move-Item $S $SO

    $oc=@(Get-Content $O|Where-Object{-not[string]::IsNullOrWhiteSpace($_)}).Count
    if($oc -gt 0){Move-Item $O $OO; Write-Host "option rows routed: $oc"}
    else{Remove-Item $O -Force; Write-Host "empty option by-product removed"}

    Remove-Item $Stage -Recurse -Force
    $stagingRoot=Join-Path $Repo "artifacts\current_run\_staging"
    if((Test-Path $stagingRoot)-and -not(Get-ChildItem $stagingRoot -Force|Select-Object -First 1)){Remove-Item $stagingRoot -Force}

    & $Python $Validator
    if($LASTEXITCODE -ne 0){throw "Semantic layout validation failed."}
}
finally{Pop-Location}
