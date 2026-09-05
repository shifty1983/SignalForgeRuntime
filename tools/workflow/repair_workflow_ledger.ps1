$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$WorkflowDir = Join-Path $Repo "workflow\current"
$LedgerPath = Join-Path $WorkflowDir "workflow_ledger.md"

New-Item -ItemType Directory -Force -Path $WorkflowDir | Out-Null

# Use a single-quoted here-string so PowerShell does not interpret backticks,
# backslashes, escape sequences, or Markdown content.
$Ledger = @'
# SignalForge Current Workflow Ledger

## Retention Policy

Keep only:

1. Canonical authority files under `data\canonical`.
2. The active run under `artifacts\current_run`.
3. Permanent workflow definitions and scripts under `workflow\current` and `tools\workflow`.

Do not create timestamped artifact histories for the new workflow.

---

## Semantic State Layout

```text
artifacts\current_run\01_state\
|
+-- fred_weekly\
|   `-- signalforge_weekly_regime_feature_history_v1511.jsonl
|
+-- regime_date_map\
|   `-- signalforge_historical_regime_date_map.json
|
+-- regime_history\
|   `-- signalforge_historical_regime_rows.jsonl
|
+-- asset_behavior\
|   +-- signalforge_asset_behavior_from_market_price_history.json
|   +-- refresh_summary.json
|   `-- historical\
|       +-- signalforge_historical_asset_behavior_rows.jsonl
|       `-- refresh_summary.json
|
+-- option_state\
|   `-- historical\
|       `-- [populated only after finalized Options refresh]
|
+-- historical_behavior\
|   `-- signalforge_historical_behavior_rows_summary.json
|
`-- feature_history\
```

---

## Historical Behavior Wrapper Rule

`signalforge.backtesting.historical_behavior_row_normalizer_cli` is a bundled producer.

The workflow wrapper must run it first into:

```text
artifacts\current_run\_staging\historical_behavior_normalizer
```

Then route the bundle outputs as follows:

```text
Asset Behavior rows
-> artifacts\current_run\01_state\asset_behavior\historical\

Regime rows
-> artifacts\current_run\01_state\regime_history\

Option Behavior rows
-> artifacts\current_run\01_state\option_state\historical\

Shared normalizer summary
-> artifacts\current_run\01_state\historical_behavior\
```

During an asset-only pass:

- If `signalforge_historical_option_behavior_rows.jsonl` contains zero rows, delete it.
- Do not retain an empty Option Behavior artifact.
- Remove the temporary staging directory after routing is complete.

---

## Accepted State

### 01A - FRED Weekly

Status: `READY`

Output:

```text
artifacts\current_run\01_state\fred_weekly\
signalforge_weekly_regime_feature_history_v1511.jsonl
```

Accepted contract:

- Date count: 1,314
- Date range: 2021-06-01 through 2026-08-24
- Historical rows changed versus prior v1.5.11: 278
- Chronology violations: 0
- Build failures: 0
- Refresh policy: full current-vintage rebaseline

### 01B1 - Current Asset Behavior

Status: `READY`

Producer:

```text
signalforge.engines.behavior.market_price_behavior_cli
```

Parameters:

- Short window: 20
- Long window: 50
- Annualization factor: 252

Output:

```text
artifacts\current_run\01_state\asset_behavior\
signalforge_asset_behavior_from_market_price_history.json
```

Accepted contract:

- Observed symbols: 194
- Ready symbols: 194
- Blockers: 0
- Market Price date range: 2021-06-01 through 2026-08-24

### 01B2 - Full-Calendar Regime Date Map

Status: `READY`

Output:

```text
artifacts\current_run\01_state\regime_date_map\
signalforge_historical_regime_date_map.json
```

Accepted contract:

- Target dates: 1,314
- Mapped dates: 1,314
- Date range: 2021-06-01 through 2026-08-24
- Unmatched dates: 0
- Weekly context failures: 0
- Accepted FRED Weekly overlay mismatches: 0
- Chronology violations: 0

### 01B3 - Historical Asset Behavior

Status: `READY`

Producer:

```text
signalforge.backtesting.historical_behavior_row_normalizer_cli
```

Wrapper policy:

```text
temporary bundle -> semantic State routing
```

Asset output:

```text
artifacts\current_run\01_state\asset_behavior\historical\
signalforge_historical_asset_behavior_rows.jsonl
```

Regime output:

```text
artifacts\current_run\01_state\regime_history\
signalforge_historical_regime_rows.jsonl
```

Shared normalizer summary:

```text
artifacts\current_run\01_state\historical_behavior\
signalforge_historical_behavior_rows_summary.json
```

Accepted contract:

- Asset Behavior rows: 254,916
- Symbols: 194
- Dates: 1,314
- Date range: 2021-06-01 through 2026-08-24
- Duplicate `(symbol,date)` keys: 0
- Engine blockers: 0

Historical Option Behavior was not materialized in this asset-only pass.

---

## 01C - Options to Option State

Status: `NEXT / BLOCKED UNTIL OPTIONS REFRESH IS FINAL`

Canonical authority:

```text
data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\
options_data\signalforge_option_contract_execution_features_v21.jsonl
```

After the Options updater completes:

1. Restage the finalized canonical Options file into:
   `artifacts\current_run\00_sources\options\`
2. Build historical Option Behavior / Option Market State.
3. Route historical Option Behavior into:
   `artifacts\current_run\01_state\option_state\historical\`
4. Update this workflow ledger and `workflow_contract.json`.

Required State domains:

- `option_behavior.*`
- `option_market.*`

---

## 01D - Unified State Feature History

Status: `BLOCKED ON 01C`

Ready inputs:

- FRED Weekly State
- Full-calendar Regime Date Map
- Current Asset Behavior
- Historical Asset Behavior

Waiting input:

- Final Options-derived State

Output location:

```text
artifacts\current_run\01_state\feature_history\
```

---

## Downstream Workflow

```text
01D Unified State Feature History
        |
        v
02 Forecast
   authority: frozen v1.4.8
        |
        v
03 Opportunity
   authority: v1.5.19
        |
        v
04 Construction
```

---

## Current Resume Point

1. Finish the Options canonical update.
2. Restage only `artifacts\current_run\00_sources\options`.
3. Build historical Option State.
4. Rebuild Unified State Feature History.
5. Run frozen Forecast v1.4.8.
6. Run Opportunity v1.5.19.
7. Continue Construction.

---

## Workflow File Update Rule

Every accepted or structurally changed stage must update all three tracking surfaces:

```text
workflow\current\workflow_contract.json
workflow\current\workflow_ledger.md
artifacts\current_run\workflow_manifest.json
```

A workflow stage is not considered complete until these tracking files reflect the accepted state.
'@

# ASCII content only; UTF8 is safe on both Windows PowerShell 5.1 and newer PowerShell.
Set-Content -Path $LedgerPath -Value $Ledger -Encoding UTF8

Write-Host "`n--- workflow ledger repaired ---"
Write-Host "path: $LedgerPath"
Write-Host "format: ASCII-only Markdown content"
Write-Host "PowerShell writer: literal single-quoted here-string"
Write-Host ""
Write-Host "No canonical or current-run data files were modified."
