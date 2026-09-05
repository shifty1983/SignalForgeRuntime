$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"

$WorkflowRoot = Join-Path $Repo "workflow\current"
$ToolsRoot    = Join-Path $Repo "tools\workflow"
$CurrentRun  = Join-Path $Repo "artifacts\current_run"

$SourceWeekly = Join-Path $Repo "artifacts\forecast_weekly_regime_history_rebuild_v1511_20260822T180300Z\signalforge_weekly_regime_feature_history_v1511.jsonl"
$DestWeeklyDir = Join-Path $CurrentRun "01_state\fred_weekly"
$DestWeekly = Join-Path $DestWeeklyDir "signalforge_weekly_regime_feature_history_v1511.jsonl"

Write-Host "`n--- initialize current SignalForge workflow + move v1.5.11 weekly regime history ---"
Write-Host "repo: $Repo"

if (-not (Test-Path $Repo)) {
    throw "Repository root does not exist: $Repo"
}

# -------------------------------------------------------------------------
# 1. Create permanent workflow/current-run scaffold.
#    We do NOT clear current_run here because the user asked to create it and
#    populate it. Existing current-run files are preserved.
# -------------------------------------------------------------------------

$Dirs = @(
    $WorkflowRoot,
    $ToolsRoot,
    (Join-Path $CurrentRun "00_sources\fred"),
    (Join-Path $CurrentRun "00_sources\market_price"),
    (Join-Path $CurrentRun "00_sources\options"),
    (Join-Path $CurrentRun "01_state\fred_weekly"),
    (Join-Path $CurrentRun "01_state\asset_behavior"),
    (Join-Path $CurrentRun "01_state\option_state"),
    (Join-Path $CurrentRun "01_state\feature_history"),
    (Join-Path $CurrentRun "02_forecast"),
    (Join-Path $CurrentRun "03_opportunity"),
    (Join-Path $CurrentRun "04_construction"),
    (Join-Path $CurrentRun "logs")
)

foreach ($Dir in $Dirs) {
    New-Item -ItemType Directory -Path $Dir -Force | Out-Null
}

Write-Host "scaffold: created/verified"

# -------------------------------------------------------------------------
# 2. Move the retained v1.5.11 weekly regime history into current_run.
# -------------------------------------------------------------------------

if (-not (Test-Path $SourceWeekly)) {
    if (Test-Path $DestWeekly) {
        Write-Host "weekly regime file is already in current_run."
    }
    else {
        throw "Weekly regime source file not found:`n$SourceWeekly"
    }
}
else {
    $SourceHash = (Get-FileHash -Algorithm SHA256 -Path $SourceWeekly).Hash.ToLowerInvariant()

    if (Test-Path $DestWeekly) {
        $DestHash = (Get-FileHash -Algorithm SHA256 -Path $DestWeekly).Hash.ToLowerInvariant()

        if ($SourceHash -ne $DestHash) {
            throw @"
Destination already exists but differs from source.

source:      $SourceWeekly
source sha:  $SourceHash

destination: $DestWeekly
dest sha:    $DestHash

No file was overwritten or deleted.
"@
        }

        Remove-Item -Path $SourceWeekly -Force
        Write-Host "destination already matched source; duplicate old copy removed."
    }
    else {
        Move-Item -Path $SourceWeekly -Destination $DestWeekly
        Write-Host "weekly regime history moved into current_run."
    }
}

if (-not (Test-Path $DestWeekly)) {
    throw "Post-move verification failed: destination does not exist."
}

$FinalHash = (Get-FileHash -Algorithm SHA256 -Path $DestWeekly).Hash.ToLowerInvariant()
$FinalSize = (Get-Item $DestWeekly).Length

# -------------------------------------------------------------------------
# 3. Write/update workflow contract and current-run manifest.
# -------------------------------------------------------------------------

$ContractPath = Join-Path $WorkflowRoot "workflow_contract.json"
$LedgerPath   = Join-Path $WorkflowRoot "workflow_ledger.md"
$ManifestPath = Join-Path $CurrentRun "workflow_manifest.json"

$Contract = [ordered]@{
    artifact_type = "signalforge_current_workflow_contract"
    version = "1.0.1"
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
        fred = "data\canonical\signalforge_pipeline\00_qc_source_root\source_support\fred_regime\fred_regime_pipeline\signalforge_fred_regime_pipeline.json"
        market_price = "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\market_price\signalforge_qc_replay_market_price_behavior_input.json"
        options = "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\signalforge_option_contract_execution_features_v21.jsonl"
    }
    current_state_outputs = [ordered]@{
        fred_weekly = "artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl"
        asset_behavior = "artifacts\current_run\01_state\asset_behavior"
        option_state = "artifacts\current_run\01_state\option_state"
        feature_history = "artifacts\current_run\01_state\feature_history"
    }
    downstream = [ordered]@{
        forecast = "artifacts\current_run\02_forecast"
        opportunity = "artifacts\current_run\03_opportunity"
        construction = "artifacts\current_run\04_construction"
    }
}

$Contract | ConvertTo-Json -Depth 10 | Set-Content -Path $ContractPath -Encoding UTF8

$Manifest = [ordered]@{
    artifact_type = "signalforge_current_run_manifest"
    workflow_contract_version = "1.0.1"
    run_state = "initialized"
    target_date = "2026-08-24"
    retention_policy = "canonical_plus_current_run_only"
    repository_root = $Repo
    files = [ordered]@{
        fred_weekly_regime_history = [ordered]@{
            path = "artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl"
            state = "retained_baseline_moved_into_current_run"
            sha256 = $FinalHash
            bytes = $FinalSize
            baseline_date_count = 1282
            baseline_date_range = @("2021-06-01", "2026-07-10")
            refresh_target_date = "2026-08-24"
        }
    }
    stages = [ordered]@{
        "00A_fred" = [ordered]@{
            state = "canonical_current"
            max_date = "2026-08-24"
        }
        "00B_market_price" = [ordered]@{
            state = "needs_max_date_verification"
        }
        "00C_options" = [ordered]@{
            state = "update_in_progress"
        }
        "01A_fred_weekly" = [ordered]@{
            state = "baseline_in_current_run_ready_for_refresh"
        }
        "01B_asset_behavior" = [ordered]@{
            state = "waiting_on_market_price_verification"
        }
        "01C_option_state" = [ordered]@{
            state = "waiting_on_options"
        }
        "01D_state_feature_history" = [ordered]@{
            state = "blocked"
        }
        "02_forecast" = [ordered]@{
            state = "blocked"
            authority = "frozen_v1.4.8"
        }
        "03_opportunity" = [ordered]@{
            state = "blocked"
            authority = "v1.5.19"
        }
        "04_construction" = [ordered]@{
            state = "blocked"
        }
    }
}

$Manifest | ConvertTo-Json -Depth 10 | Set-Content -Path $ManifestPath -Encoding UTF8

$Ledger = @"
# SignalForge Current Workflow Ledger

## Retention Policy

Keep only:
1. canonical data authorities;
2. files for the current workflow run.

Permanent workflow definitions/scripts are retained as repo source.

## Current Canonical Authorities

### FRED
data\canonical\signalforge_pipeline\00_qc_source_root\source_support\fred_regime\fred_regime_pipeline\signalforge_fred_regime_pipeline.json

### Market Price
data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\market_price\signalforge_qc_replay_market_price_behavior_input.json

### Options
data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\signalforge_option_contract_execution_features_v21.jsonl

## Current State Workflow

FRED canonical
  -> FRED Weekly
  -> artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl

Market Price canonical
  -> Asset Behavior
  -> artifacts\current_run\01_state\asset_behavior

Options canonical
  -> Option State
  -> artifacts\current_run\01_state\option_state

These three branches converge into:

artifacts\current_run\01_state\feature_history

Then:

State -> Forecast v1.4.8 -> Opportunity v1.5.19 -> Construction

## Current FRED Weekly Baseline

Path:
artifacts\current_run\01_state\fred_weekly\signalforge_weekly_regime_feature_history_v1511.jsonl

SHA256:
$FinalHash

Bytes:
$FinalSize

Existing baseline:
1282 dates, 2021-06-01 through 2026-07-10.

Refresh target:
2026-08-24.
"@

Set-Content -Path $LedgerPath -Value $Ledger -Encoding UTF8

Write-Host ""
Write-Host "--- completed ---"
Write-Host "workflow contract: $ContractPath"
Write-Host "workflow ledger:   $LedgerPath"
Write-Host "run manifest:      $ManifestPath"
Write-Host "weekly regime:     $DestWeekly"
Write-Host "sha256:            $FinalHash"
Write-Host "bytes:             $FinalSize"
Write-Host ""
Write-Host "Old JSONL copy has been removed from its prior artifact directory."
Write-Host "The old directory itself was NOT deleted."
Write-Host "No canonical files were modified."
