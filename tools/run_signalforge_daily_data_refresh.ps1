# Stage 41C generated manual daily data refresh scaffold.
#
# Usage:
#   .\tools\run_signalforge_daily_data_refresh.ps1 -RunDate 20260709
#
# Before running:
#   Place QC exported files here:
#     data\incoming\quantconnect\daily\<RunDate>\
#       underlying_eod_prices.jsonl.gz
#       option_universe_eod.jsonl.gz
#       option_quote_eod.jsonl.gz
#       manifest.json

param(
  [Parameter(Mandatory=$true)]
  [string]$RunDate,

  [string]$RepoRoot = "C:\Users\02011715\Documents\SignalForgeRuntime"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

cd $RepoRoot
$env:PYTHONPATH = "src"

$InputDir = "data\incoming\quantconnect\daily\$RunDate"
$SummaryDir = "artifacts\daily_data_refresh_$RunDate"
New-Item -ItemType Directory -Force -Path $SummaryDir | Out-Null

"`n--- importing QuantConnect daily EOD delta ---"

python tools\quantconnect\signalforge_daily_eod_delta_importer.py `
  --input-dir $InputDir `
  --output-root data\runtime `
  --summary-path "$SummaryDir\signalforge_daily_eod_delta_import_summary.json"

"`n--- daily data freshness gate after import ---"

python tools\stage41b_daily_data_freshness_gate.py

Copy-Item `
  "artifacts\stage41b_daily_data_freshness_gate\signalforge_stage41b_daily_data_freshness_gate_summary.json" `
  "$SummaryDir\signalforge_stage41b_daily_data_freshness_gate_after_import_summary.json" `
  -Force

"`n--- refresh complete ---"
Get-Content "$SummaryDir\signalforge_daily_eod_delta_import_summary.json" -Raw | ConvertFrom-Json |
  Select-Object artifact_type,is_ready,input_dir,output_root |
  Format-List

Get-Content "$SummaryDir\signalforge_stage41b_daily_data_freshness_gate_after_import_summary.json" -Raw | ConvertFrom-Json |
  Select-Object artifact_type,is_ready,readiness_state,missing_surface_count,stale_surface_count |
  Format-List
