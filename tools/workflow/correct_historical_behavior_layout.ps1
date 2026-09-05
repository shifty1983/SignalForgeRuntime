$ErrorActionPreference="Stop"
$Repo="C:\Users\02011715\Documents\SignalForgeRuntime"
$Python=Join-Path $Repo ".venv\Scripts\python.exe"
$Old=Join-Path $Repo "artifacts\current_run\01_state\asset_behavior\historical"
$RegimeDir=Join-Path $Repo "artifacts\current_run\01_state\regime_history"
$OptionDir=Join-Path $Repo "artifacts\current_run\01_state\option_state\historical"
$SummaryDir=Join-Path $Repo "artifacts\current_run\01_state\historical_behavior"
foreach($d in @($RegimeDir,$OptionDir,$SummaryDir)){New-Item -ItemType Directory -Force $d|Out-Null}

$oldR=Join-Path $Old "signalforge_historical_regime_rows.jsonl"
$oldO=Join-Path $Old "signalforge_historical_option_behavior_rows.jsonl"
$oldS=Join-Path $Old "signalforge_historical_behavior_rows_summary.json"
$newR=Join-Path $RegimeDir "signalforge_historical_regime_rows.jsonl"
$newO=Join-Path $OptionDir "signalforge_historical_option_behavior_rows.jsonl"
$newS=Join-Path $SummaryDir "signalforge_historical_behavior_rows_summary.json"

function Move-Safe($src,$dst){
    if(Test-Path $src){
        if(Test-Path $dst){
            $h1=(Get-FileHash -Algorithm SHA256 $src).Hash
            $h2=(Get-FileHash -Algorithm SHA256 $dst).Hash
            if($h1 -ne $h2){throw "Destination differs: $dst"}
            Remove-Item $src -Force
        }else{Move-Item $src $dst}
    }
}

Write-Host "`n--- correct existing historical behavior layout ---"
Move-Safe $oldR $newR
if(-not(Test-Path $newR)){throw "Regime rows missing after correction."}

if(Test-Path $oldO){
    $c=@(Get-Content $oldO|Where-Object{-not[string]::IsNullOrWhiteSpace($_)}).Count
    if($c -eq 0){Remove-Item $oldO -Force; Write-Host "empty option by-product removed"}
    else{Move-Safe $oldO $newO}
}
if(Test-Path $newO){
    $c=@(Get-Content $newO|Where-Object{-not[string]::IsNullOrWhiteSpace($_)}).Count
    if($c -eq 0){Remove-Item $newO -Force}
}

Move-Safe $oldS $newS
if(-not(Test-Path $newS)){throw "Normalizer summary missing after correction."}

$Asset=Join-Path $Old "signalforge_historical_asset_behavior_rows.jsonl"
if(-not(Test-Path $Asset)){throw "Asset history missing: $Asset"}

$Workflow=Join-Path $Repo "workflow\current"
New-Item -ItemType Directory -Force $Workflow|Out-Null
$ContractPath=Join-Path $Workflow "workflow_contract.json"
$LedgerPath=Join-Path $Workflow "workflow_ledger.md"

$Contract=[ordered]@{
 artifact_type="signalforge_current_workflow_contract"
 version="1.1.1"
 repository_root=$Repo
 retention_policy=[ordered]@{
   canonical_files="retain"
   current_run_files="retain_until_next_run"
   historical_timestamped_run_directories="do_not_create_for_new_workflow"
   workflow_definition_files="retain_in_repo"
 }
 state_layout=[ordered]@{
   fred_weekly="artifacts\current_run\01_state\fred_weekly"
   regime_date_map="artifacts\current_run\01_state\regime_date_map"
   regime_history="artifacts\current_run\01_state\regime_history"
   asset_behavior_current="artifacts\current_run\01_state\asset_behavior"
   asset_behavior_historical="artifacts\current_run\01_state\asset_behavior\historical"
   option_state_historical="artifacts\current_run\01_state\option_state\historical"
   historical_behavior_normalizer_summary="artifacts\current_run\01_state\historical_behavior"
   unified_feature_history="artifacts\current_run\01_state\feature_history"
 }
 accepted=[ordered]@{
   fred_weekly=[ordered]@{state="ready";date_count=1314;date_range=@("2021-06-01","2026-08-24")}
   current_asset_behavior=[ordered]@{state="ready";symbol_count=194}
   regime_date_map=[ordered]@{state="ready";date_count=1314}
   historical_asset_behavior=[ordered]@{
      state="ready";row_count=254916;symbol_count=194;date_count=1314
      output="artifacts\current_run\01_state\asset_behavior\historical\signalforge_historical_asset_behavior_rows.jsonl"
      regime_rows="artifacts\current_run\01_state\regime_history\signalforge_historical_regime_rows.jsonl"
      option_rows="not_materialized_asset_only_pass"
      normalizer_summary="artifacts\current_run\01_state\historical_behavior\signalforge_historical_behavior_rows_summary.json"
   }
 }
 next_action=[ordered]@{
   stage="01C"
   action="restage finalized options canonical then build historical option state into 01_state\option_state\historical"
 }
}
$Contract|ConvertTo-Json -Depth 20|Set-Content $ContractPath -Encoding UTF8

$Ledger=@"
# SignalForge Current Workflow Ledger

## Semantic State Layout

```text
artifacts\current_run\01_state\
├── fred_weekly\
├── regime_date_map\
├── regime_history\
│   └── signalforge_historical_regime_rows.jsonl
├── asset_behavior\
│   ├── signalforge_asset_behavior_from_market_price_history.json
│   └── historical\
│       └── signalforge_historical_asset_behavior_rows.jsonl
├── option_state\
│   └── historical\
│       └── [populated only after finalized Options refresh]
├── historical_behavior\
│   └── signalforge_historical_behavior_rows_summary.json
└── feature_history\
```

## Wrapper rule

`historical_behavior_row_normalizer_cli` is a bundled producer. The workflow wrapper
must run it into `artifacts\current_run\_staging\historical_behavior_normalizer`,
then route:

- Asset rows -> `01_state\asset_behavior\historical`
- Regime rows -> `01_state\regime_history`
- Option rows -> `01_state\option_state\historical`
- Shared summary -> `01_state\historical_behavior`

During an asset-only pass, an empty Option Behavior file is deleted.
The staging directory is removed after routing.

## Accepted State

- FRED Weekly: READY, 1,314 dates through 2026-08-24.
- Current Asset Behavior: READY, 194/194 symbols.
- Regime date map: READY, 1,314 dates.
- Historical Asset Behavior: READY, 254,916 rows.
- Historical Regime rows: retained in `regime_history`.
- Historical Option Behavior: not materialized yet.
- Next: finalized Options -> Option State -> unified State.
"@
Set-Content $LedgerPath $Ledger -Encoding UTF8

& $Python (Join-Path $Repo "tools\workflow\validate_current_historical_asset_behavior.py")
if($LASTEXITCODE -ne 0){throw "Corrected layout validation failed."}

Write-Host "`n--- correction complete ---"
Write-Host "asset:   $Asset"
Write-Host "regime:  $newR"
Write-Host "option:  not materialized for asset-only pass"
Write-Host "summary: $newS"
Write-Host "workflow contract: 1.1.1"
