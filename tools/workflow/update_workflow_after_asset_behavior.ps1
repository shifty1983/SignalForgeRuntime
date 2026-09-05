$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$WorkflowDir = Join-Path $Repo "workflow\current"
$ContractPath = Join-Path $WorkflowDir "workflow_contract.json"
$LedgerPath = Join-Path $WorkflowDir "workflow_ledger.md"
$RunManifestPath = Join-Path $Repo "artifacts\current_run\workflow_manifest.json"

$FredWeekly = Join-Path $Repo "artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl"
$FredWeeklySummary = Join-Path $Repo "artifacts\current_run\01_state\fred_weekly\refresh_summary.json"
$RegimeMap = Join-Path $Repo "artifacts\current_run\01_state\regime_date_map\signalforge_historical_regime_date_map.json"
$RegimeMapSummary = Join-Path $Repo "artifacts\current_run\01_state\regime_date_map\refresh_summary.json"
$AssetCurrent = Join-Path $Repo "artifacts\current_run\01_state\asset_behavior\signalforge_asset_behavior_from_market_price_history.json"
$AssetCurrentSummary = Join-Path $Repo "artifacts\current_run\01_state\asset_behavior\refresh_summary.json"
$AssetHistorical = Join-Path $Repo "artifacts\current_run\01_state\asset_behavior\historical\signalforge_historical_asset_behavior_rows.jsonl"
$AssetHistoricalSummary = Join-Path $Repo "artifacts\current_run\01_state\asset_behavior\historical\refresh_summary.json"

foreach ($Path in @(
    $FredWeekly, $FredWeeklySummary,
    $RegimeMap, $RegimeMapSummary,
    $AssetCurrent, $AssetCurrentSummary,
    $AssetHistorical, $AssetHistoricalSummary
)) {
    if (-not (Test-Path $Path)) {
        throw "Required accepted artifact missing: $Path"
    }
}

New-Item -ItemType Directory -Path $WorkflowDir -Force | Out-Null

$FredS = Get-Content $FredWeeklySummary -Raw | ConvertFrom-Json
$MapS = Get-Content $RegimeMapSummary -Raw | ConvertFrom-Json
$AssetS = Get-Content $AssetCurrentSummary -Raw | ConvertFrom-Json
$HistS = Get-Content $AssetHistoricalSummary -Raw | ConvertFrom-Json

if (-not $FredS.is_ready) { throw "FRED Weekly summary is not ready." }
if (-not $MapS.is_ready) { throw "Regime map summary is not ready." }
if (-not $AssetS.is_ready) { throw "Current Asset Behavior summary is not ready." }
if (-not $HistS.is_ready) { throw "Historical Asset Behavior summary is not ready." }

$Contract = [ordered]@{
    artifact_type = "signalforge_current_workflow_contract"
    version = "1.1.0"
    repository_root = $Repo
    retention_policy = [ordered]@{
        canonical_files = "retain"
        current_run_files = "retain_until_next_run"
        historical_timestamped_run_directories = "do_not_create_for_new_workflow"
        workflow_definition_files = "retain_in_repo"
        canonical_mutation = "only_after_explicit_validation_gate"
    }
    current_run_root = "artifacts\current_run"

    canonical_authorities = [ordered]@{
        fred = [ordered]@{
            path = "data\canonical\signalforge_pipeline\00_qc_source_root\source_support\fred_regime\fred_regime_pipeline\signalforge_fred_regime_pipeline.json"
            state = "current"
            known_max_date = "2026-08-24"
        }
        market_price = [ordered]@{
            path = "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\market_price\signalforge_qc_replay_market_price_behavior_input.json"
            state = "current"
            known_max_date = "2026-08-24"
        }
        options = [ordered]@{
            path = "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\signalforge_option_contract_execution_features_v21.jsonl"
            state = "update_in_progress_or_pending_restage"
        }
    }

    stages = @(
        [ordered]@{
            stage_id = "00A"
            name = "fred_canonical_authority"
            state = "ready"
            output = "data\canonical\signalforge_pipeline\00_qc_source_root\source_support\fred_regime\fred_regime_pipeline\signalforge_fred_regime_pipeline.json"
            downstream = "01A"
        },
        [ordered]@{
            stage_id = "00B"
            name = "market_price_canonical_authority"
            state = "ready"
            output = "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\market_price\signalforge_qc_replay_market_price_behavior_input.json"
            downstream = @("01B1", "01B3")
        },
        [ordered]@{
            stage_id = "00C"
            name = "options_canonical_authority"
            state = "in_progress_or_pending_restage"
            output = "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\signalforge_option_contract_execution_features_v21.jsonl"
            downstream = "01C"
        },
        [ordered]@{
            stage_id = "01A"
            name = "fred_weekly_state_full_rebaseline"
            state = "ready"
            policy = "full_current_vintage_rebaseline"
            input = "artifacts\current_run\00_sources\fred\signalforge_fred_regime_pipeline.json"
            market_calendar = "artifacts\current_run\00_sources\market_price\signalforge_qc_replay_market_price_behavior_input.json"
            output = "artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl"
            summary = "artifacts\current_run\01_state\fred_weekly\refresh_summary.json"
            date_count = 1314
            date_range = @("2021-06-01", "2026-08-24")
            historical_rows_changed_vs_old_v1511 = 278
            chronology_violation_count = 0
            build_failure_count = 0
            sha256 = (Get-FileHash -Algorithm SHA256 $FredWeekly).Hash.ToLowerInvariant()
            downstream = "01B2"
        },
        [ordered]@{
            stage_id = "01B1"
            name = "current_asset_behavior"
            state = "ready"
            producer = "signalforge.engines.behavior.market_price_behavior_cli"
            parameters = [ordered]@{
                short_window = 20
                long_window = 50
                annualization_factor = 252
            }
            input = "artifacts\current_run\00_sources\market_price\signalforge_qc_replay_market_price_behavior_input.json"
            output = "artifacts\current_run\01_state\asset_behavior\signalforge_asset_behavior_from_market_price_history.json"
            summary = "artifacts\current_run\01_state\asset_behavior\refresh_summary.json"
            symbol_count = 194
            source_date_range = @("2021-06-01", "2026-08-24")
            blocker_count = 0
            sha256 = (Get-FileHash -Algorithm SHA256 $AssetCurrent).Hash.ToLowerInvariant()
        },
        [ordered]@{
            stage_id = "01B2"
            name = "full_calendar_regime_date_map"
            state = "ready"
            producer = "scripts.build_historical_regime_date_map reusable internals"
            input = "artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl"
            output = "artifacts\current_run\01_state\regime_date_map\signalforge_historical_regime_date_map.json"
            summary = "artifacts\current_run\01_state\regime_date_map\refresh_summary.json"
            date_iterator = "accepted_fred_weekly_feature_dates"
            date_count = 1314
            date_range = @("2021-06-01", "2026-08-24")
            unmatched_date_count = 0
            weekly_context_failure_count = 0
            accepted_overlay_mismatch_count = 0
            chronology_violation_count = 0
            sha256 = (Get-FileHash -Algorithm SHA256 $RegimeMap).Hash.ToLowerInvariant()
            downstream = "01B3"
        },
        [ordered]@{
            stage_id = "01B3"
            name = "historical_asset_behavior"
            state = "ready"
            producer = "signalforge.backtesting.historical_behavior_row_normalizer_cli"
            parameters = [ordered]@{
                short_window = 20
                long_window = 50
                option_behavior_input = "omitted_asset_only_pass"
            }
            regime_map = "artifacts\current_run\01_state\regime_date_map\signalforge_historical_regime_date_map.json"
            market_price = "artifacts\current_run\00_sources\market_price\signalforge_qc_replay_market_price_behavior_input.json"
            output = "artifacts\current_run\01_state\asset_behavior\historical\signalforge_historical_asset_behavior_rows.jsonl"
            summary = "artifacts\current_run\01_state\asset_behavior\historical\refresh_summary.json"
            row_count = 254916
            symbol_count = 194
            date_count = 1314
            date_range = @("2021-06-01", "2026-08-24")
            duplicate_symbol_date_key_count = 0
            blocker_count = 0
            sha256 = (Get-FileHash -Algorithm SHA256 $AssetHistorical).Hash.ToLowerInvariant()
            downstream = "01D"
        },
        [ordered]@{
            stage_id = "01C"
            name = "options_to_option_state"
            state = "blocked_on_options_refresh"
            input = "artifacts\current_run\00_sources\options\signalforge_option_contract_execution_features_v21.jsonl"
            expected_outputs = @(
                "option_behavior.*",
                "option_market.*"
            )
            downstream = "01D"
        },
        [ordered]@{
            stage_id = "01D"
            name = "unified_state_feature_history"
            state = "blocked_on_01C"
            ready_inputs = @(
                "01A_fred_weekly_state_full_rebaseline",
                "01B3_historical_asset_behavior"
            )
            waiting_inputs = @(
                "01C_options_to_option_state"
            )
            output = "artifacts\current_run\01_state\feature_history"
            downstream = "02"
        },
        [ordered]@{
            stage_id = "02"
            name = "forecast"
            state = "blocked_on_state"
            authority = "frozen_v1.4.8"
            output = "artifacts\current_run\02_forecast"
            downstream = "03"
        },
        [ordered]@{
            stage_id = "03"
            name = "opportunity"
            state = "blocked_on_forecast"
            authority = "v1.5.19"
            output = "artifacts\current_run\03_opportunity"
            downstream = "04"
        },
        [ordered]@{
            stage_id = "04"
            name = "construction"
            state = "blocked_on_opportunity"
            output = "artifacts\current_run\04_construction"
        }
    )

    next_action = [ordered]@{
        stage = "01C"
        action = "restage final options canonical after updater completes, then rebuild historical option behavior and option_market features"
    }
}

$Contract | ConvertTo-Json -Depth 20 | Set-Content -Path $ContractPath -Encoding UTF8

$Ledger = @"
# SignalForge Current Workflow Ledger

## Retention Policy

Keep only:

1. canonical authority files under `data\canonical`;
2. the active run under `artifacts\current_run`;
3. permanent workflow definitions/scripts under `workflow\current` and `tools\workflow`.

Do not create timestamped artifact histories for the new workflow.

---

## Current Workflow State

```text
00 SOURCES
│
├── FRED canonical                         READY
│     ↓
│   01A FRED Weekly full rebaseline        READY
│     1,314 dates
│     2021-06-01 .. 2026-08-24
│     278 historical rows changed
│     chronology violations 0
│     build failures 0
│
├── Market Price canonical                 READY
│     ├── 01B1 Current Asset Behavior      READY
│     │     194 / 194 symbols
│     │
│     └── 01B2 Regime Date Map             READY
│            1,314 / 1,314 dates
│            ↓
│         01B3 Historical Asset Behavior   READY
│            254,916 rows
│            194 symbols × 1,314 dates
│            duplicate keys 0
│
└── Options canonical                      UPDATE IN PROGRESS / RESTAGE PENDING
      ↓
    01C Option State                        BLOCKED ON OPTIONS
      option_behavior.*
      option_market.*

01A + 01B3 + 01C
        ↓
01D Unified State Feature History           BLOCKED ON 01C
        ↓
02 Forecast v1.4.8                          BLOCKED
        ↓
03 Opportunity v1.5.19                     BLOCKED
        ↓
04 Construction                            BLOCKED
```

---

## 00A — FRED Canonical Authority

Canonical:

`data\canonical\signalforge_pipeline\00_qc_source_root\source_support\fred_regime\fred_regime_pipeline\signalforge_fred_regime_pipeline.json`

Known current max date:

`2026-08-24`

---

## 00B — Market Price Canonical Authority

Canonical:

`data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\market_price\signalforge_qc_replay_market_price_behavior_input.json`

Staged source:

`artifacts\current_run\00_sources\market_price\signalforge_qc_replay_market_price_behavior_input.json`

Verified source date range:

`2021-06-01 .. 2026-08-24`

---

## 00C — Options Canonical Authority

Canonical:

`data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\signalforge_option_contract_execution_features_v21.jsonl`

State:

**UPDATE IN PROGRESS / FINAL RESTAGE PENDING**

When complete, replace the staged current-run Options snapshot before running 01C.

---

## 01A — FRED Weekly Full Rebaseline

Input:

`artifacts\current_run\00_sources\fred\signalforge_fred_regime_pipeline.json`

Market-calendar authority:

`artifacts\current_run\00_sources\market_price\signalforge_qc_replay_market_price_behavior_input.json`

Output:

`artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl`

Accepted:

- 1,314 dates
- 2021-06-01 through 2026-08-24
- 278 historical rows changed vs prior v1.5.11
- chronology violations: 0
- build failures: 0
- SHA256: $((Get-FileHash -Algorithm SHA256 $FredWeekly).Hash.ToLowerInvariant())

Policy:

`full_current_vintage_rebaseline`

---

## 01B1 — Current Asset Behavior

Producer:

`signalforge.engines.behavior.market_price_behavior_cli`

Parameters:

- short window: 20
- long window: 50
- annualization: 252

Output:

`artifacts\current_run\01_state\asset_behavior\signalforge_asset_behavior_from_market_price_history.json`

Accepted:

- 194 observed symbols
- 194 ready symbols
- 0 blockers
- source range 2021-06-01 through 2026-08-24
- SHA256: $((Get-FileHash -Algorithm SHA256 $AssetCurrent).Hash.ToLowerInvariant())

---

## 01B2 — Full-Calendar Regime Date Map

Output:

`artifacts\current_run\01_state\regime_date_map\signalforge_historical_regime_date_map.json`

Accepted:

- 1,314 target dates
- 1,314 mapped dates
- unmatched dates: 0
- weekly context failures: 0
- accepted FRED Weekly overlay mismatches: 0
- chronology violations: 0
- SHA256: $((Get-FileHash -Algorithm SHA256 $RegimeMap).Hash.ToLowerInvariant())

---

## 01B3 — Historical Asset Behavior

Producer:

`signalforge.backtesting.historical_behavior_row_normalizer_cli`

Inputs:

- current full-calendar regime date map
- staged Market Price authority

Options input:

`omitted` for the asset-only pass.

Output:

`artifacts\current_run\01_state\asset_behavior\historical\signalforge_historical_asset_behavior_rows.jsonl`

Accepted:

- 254,916 rows
- 194 symbols
- 1,314 dates
- 2021-06-01 through 2026-08-24
- duplicate `(symbol,date)` keys: 0
- engine blockers: 0
- SHA256: $((Get-FileHash -Algorithm SHA256 $AssetHistorical).Hash.ToLowerInvariant())

---

## 01C — Options → Option State

State:

**NEXT / BLOCKED UNTIL OPTIONS UPDATE COMPLETES**

Required input after final restage:

`artifacts\current_run\00_sources\options\signalforge_option_contract_execution_features_v21.jsonl`

Required State domains:

- `option_behavior.*`
- `option_market.*`

The existing historical behavior normalizer can emit historical option behavior when the finalized option-behavior source is supplied.

---

## 01D — Unified State Feature History

State:

**BLOCKED ONLY ON OPTIONS-DERIVED STATE**

Ready:

- FRED Weekly
- full-calendar regime date map
- current Asset Behavior
- historical Asset Behavior

Waiting:

- historical Option Behavior / Option Market features

After 01C is accepted, rebuild the unified State feature history on the fully refreshed upstream basis.

---

## Downstream

Forecast authority:

`frozen v1.4.8`

Opportunity authority:

`v1.5.19`

Construction follows Opportunity after the refreshed State/Forecast path is proven.

---

## Next Resume Point

1. Finish Options canonical update.
2. Restage only `00_sources\options`.
3. Build historical Option State.
4. Rebuild unified State feature history.
5. Run frozen Forecast v1.4.8.
6. Run Opportunity v1.5.19.
7. Continue Construction.
"@

Set-Content -Path $LedgerPath -Value $Ledger -Encoding UTF8

# Update current-run manifest with the permanent workflow contract version.
if (Test-Path $RunManifestPath) {
    $RunManifest = Get-Content $RunManifestPath -Raw | ConvertFrom-Json
}
else {
    $RunManifest = New-Object PSObject
}

$RunManifest | Add-Member -MemberType NoteProperty -Name workflow_contract_version -Value "1.1.0" -Force
$RunManifest | Add-Member -MemberType NoteProperty -Name workflow_definition_updated_at -Value ((Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")) -Force
$RunManifest | ConvertTo-Json -Depth 20 | Set-Content -Path $RunManifestPath -Encoding UTF8

Write-Host "`n--- workflow definition updated ---"
Write-Host "contract: $ContractPath"
Write-Host "ledger:   $LedgerPath"
Write-Host "manifest: $RunManifestPath"
Write-Host ""
Write-Host "workflow contract version: 1.1.0"
Write-Host "next stage: 01C Options -> Option State"
