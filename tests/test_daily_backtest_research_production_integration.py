from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = (
    REPO_ROOT
    / "tools"
    / "quantconnect"
    / "generate_signalforge_daily_backtest_research_export.py"
)
UNIVERSE_YAML = REPO_ROOT / "config" / "universes.yaml"
BACKFILL = (
    REPO_ROOT
    / "src"
    / "signalforge"
    / "data"
    / "daily_eod_backfill_cli.py"
)
DAILY = (
    REPO_ROOT
    / "src"
    / "signalforge"
    / "data"
    / "daily_refresh_cli.py"
)
WRAPPER = REPO_ROOT / "tools" / "run_signalforge_daily_refresh.ps1"

def test_production_generator_builds_compact_backtest_and_research(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            str(GENERATOR),
            "--run-date",
            "2026-07-13",
            "--universe-yaml",
            str(UNIVERSE_YAML),
            "--output-dir",
            str(tmp_path),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr or result.stdout

    manifest_path = tmp_path / "latest_backtest_research_generation_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest["is_ready"] is True
    assert manifest["production_daily_workflow_mutated"] is True
    assert manifest["symbol_count"] > 0
    assert manifest["backtest_bytes"] < 40_000
    assert manifest["backtest_cloud_editor_headroom_bytes"] > 0
    assert manifest["retention_policy_version"] == "contract_requirement_retention_v2_structural_surface"
    assert manifest["contract_requirement_mode"] == (
        "broad_surface_pre_strategy_decision_empty_requirements"
    )
    assert manifest["acquisition_profile"] == {
        "profile_version": "eod_hourly_chain_close_window_quotes_v2_structural_surface",
        "underlying_resolution": "daily",
        "option_chain_resolution": "hour",
        "option_chain_capture_not_before": "15:30",
        "exact_quote_resolution": "minute",
        "exact_quote_window": "15:00-16:01",
        "exact_quote_lookback_minutes": 61,
        "expected_runtime_target_minutes": "15-30",
        "hard_runtime_ceiling_minutes": 60,
    }

    backtest = Path(manifest["backtest_script"]).read_text(encoding="utf-8")
    expanded = Path(manifest["expanded_backtest_script"]).read_text(
        encoding="utf-8"
    )
    research = Path(manifest["research_script"]).read_text(encoding="utf-8")

    ast.parse(backtest)
    ast.parse(expanded)
    ast.parse(research)

    assert "exec(gzip.decompress(base64.b64decode(" in backtest
    assert "QuoteBar" in expanded
    assert "zero_size_locked_quote" in expanded
    assert "retain_option_rows(" in expanded
    assert "underlying_eod_prices.json" in expanded
    assert "signalforge_daily_backtest_export.v3_eod_snapshot" in expanded
    assert "eod_hourly_chain_close_window_quotes_v2_structural_surface" in expanded
    assert "OPTION_CHAIN_CAPTURE_HOUR = 15" in expanded
    assert "OPTION_CHAIN_CAPTURE_MINUTE = 30" in expanded
    assert "EXACT_QUOTE_WINDOW_START_HOUR = 15" in expanded
    assert "EXACT_QUOTE_WINDOW_START_MINUTE = 0" in expanded
    assert "EXACT_QUOTE_WINDOW_END_HOUR = 16" in expanded
    assert "EXACT_QUOTE_WINDOW_END_MINUTE = 1" in expanded
    assert "Resolution.Daily" in expanded
    assert "Resolution.Hour" in expanded
    assert "RUN_DATE + \" 09:30:00\"" not in expanded

    initialize_section = expanded.split(
        "    def Initialize(self):",
        1,
    )[1].split(
        "    def OnData(self, data):",
        1,
    )[0]
    assert "self.AddEquity(" in initialize_section
    assert "Resolution.Daily" in initialize_section
    assert "self.AddOption(" in initialize_section
    assert "Resolution.Hour" in initialize_section

    capture_section = expanded.split(
        "    def _capture_option_chains(self, data):",
        1,
    )[1].split(
        "    def _chain_ticker(self, chain):",
        1,
    )[0]
    assert "is_close_snapshot" in capture_section
    assert "_preclose_chain_event_counts" in capture_section
    assert "stale_keys" in capture_section

    exact_quote_section = expanded.split(
        "    def _exact_quote(",
        1,
    )[1].split(
        "    def _quote_from_bar",
        1,
    )[0]
    assert "EXACT_QUOTE_WINDOW_END_HOUR" in exact_quote_section
    assert "EXACT_QUOTE_LOOKBACK_MINUTES" in exact_quote_section
    assert "timedelta(" in exact_quote_section
    assert "Resolution.Minute" in exact_quote_section

    assert "SF_BATCH_JSONL_BEGIN" in research
    assert "<textarea" in research


def test_daily_queue_uses_backtest_research_state_and_single_date_policy():
    source = BACKFILL.read_text(encoding="utf-8")

    assert "MAX_BATCH_SIZE = 1" in source
    assert "PRODUCTION_BACKTEST_BATCH_SIZE = 1" in source
    assert "generate_signalforge_daily_backtest_research_export.py" in source
    assert '"state": "backtest_research_ready"' in source
    assert '"backtest_script"' in source
    assert '"research_script"' in source
    assert '"backtest_research_ready",\n        "ingest_failed"' in source
    assert "PRODUCTION_EXPORT_SCHEMA_VERSION" in source
    assert "PRODUCTION_ACQUISITION_PROFILE_VERSION" in source
    assert "production_manifest_blockers" in source
    assert "production_retained_incomplete_quotes" in source
    assert '"acquisition_profile": acquisition_profile' in source


def test_daily_start_migrates_legacy_research_only_batch():
    source = DAILY.read_text(encoding="utf-8")

    assert "DEFAULT_BATCH_SIZE = 1" in source
    assert 'state == "research_script_ready" and not has_backtest' in source
    assert "clear_replaceable_current_batch" in source
    assert "generate_batch(queue, trading_days=1)" in source
    assert 'regenerate_reason = "stale_acquisition_profile"' in source
    assert "PRODUCTION_ACQUISITION_PROFILE_VERSION" in source


def test_wrapper_copies_backtest_and_opens_research():
    source = WRAPPER.read_text(encoding="utf-8")

    assert "[ValidateRange(1, 1)]" in source
    assert '[int]$BatchSize = 1' in source
    assert 'state -eq "backtest_research_ready"' in source
    assert "$BacktestScript = [string]$CurrentBatch.backtest_script" in source
    assert "$ResearchScript = [string]$CurrentBatch.research_script" in source
    assert "Set-Clipboard -Value $BacktestText" in source
    assert "Start-Process" in source
    assert "research script opened locally: yes" in source
    assert ".\\tools\\run_signalforge_daily_refresh.ps1 finish" in source
    assert 'ExpectedProfile = "eod_hourly_chain_close_window_quotes_v2_structural_surface"' in source
    assert 'Write-Host "acquisition profile:"' in source
    assert 'Write-Host "exact quote window:"' in source



def test_market_preflight_accepts_production_symbols_inventory():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "signalforge_daily_eod_backfill_cli",
        BACKFILL,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.manifest_symbol_inventory({
        "symbol_count": 3,
        "symbols": ["SPY", "qqq", "IWM"],
    }) == ["IWM", "QQQ", "SPY"]

    assert module.manifest_symbol_inventory({
        "symbol_reports": [
            {"symbol": "SPY"},
            {"underlying_symbol": "QQQ"},
        ],
    }) == ["QQQ", "SPY"]


def test_exporter_emits_legacy_and_current_symbol_inventories():
    source = GENERATOR.read_text(encoding="utf-8")

    assert '"symbols": list(SYMBOLS)' in source
    assert '"symbol_reports": [' in source
    assert '{"symbol": symbol}' in source
