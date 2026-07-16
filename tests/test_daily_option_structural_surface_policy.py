from __future__ import annotations

import ast
import importlib.util
import math
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = REPO_ROOT / "tools/quantconnect/generate_signalforge_daily_backtest_research_export.py"


def _policy_namespace() -> dict[str, Any]:
    sys.path.insert(0, str(GENERATOR.parent))
    spec = importlib.util.spec_from_file_location("sf_daily_generator", GENERATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    template = module.BACKTEST_TEMPLATE
    start = template.index("# SIGNALFORGE_ORIGINAL_RETENTION_POLICY_BEGIN")
    end = template.index("# SIGNALFORGE_ORIGINAL_RETENTION_POLICY_END")
    block = template[start:end]
    namespace: dict[str, Any] = {
        "Any": Any,
        "Counter": Counter,
        "date": date,
        "math": math,
    }
    exec(block, namespace)
    return namespace


def _row(**overrides: Any) -> dict[str, Any]:
    row = {
        "underlying_symbol": "SPY",
        "option_symbol": "SPY  260821C00500000",
        "contract_symbol": "SPY  260821C00500000",
        "quote_date": "2026-07-13",
        "expiration": "2026-08-21",
        "dte": 39,
        "right": "call",
        "strike": 500,
        "underlying_price": 500,
        "bid": 1.00,
        "ask": 1.50,
        "spread_pct": 0.40,
        "open_interest": 1,
        "volume": 0,
        "delta": 0.50,
        "last": 1.25,
    }
    row.update(overrides)
    return row


def test_low_liquidity_and_wide_spread_are_retained_as_source_rows() -> None:
    ns = _policy_namespace()
    result = ns["retain_option_rows"](
        [_row()],
        bundle={"decision_date": "2026-07-13", "symbol": "SPY"},
        general_limit=100,
        requirement_limit=100,
        total_limit=200,
    )
    assert len(result["retained_rows"]) == 1
    row = result["retained_rows"][0]
    assert row["source_eligible"] is True
    assert row["liquidity_eligible"] is False
    assert row["execution_eligible"] is False
    assert row["liquidity_reasons"] == ["open_interest_below_100", "volume_below_1"]
    assert row["execution_reasons"] == ["spread_above_15_pct"]
    assert result["manifest"]["source_filter_pass_count"] == 1
    assert result["manifest"]["trade_quality_eligible_count"] == 0


def test_incomplete_quote_remains_a_source_integrity_rejection() -> None:
    ns = _policy_namespace()
    result = ns["retain_option_rows"](
        [_row(bid=None)],
        bundle={"decision_date": "2026-07-13", "symbol": "SPY"},
    )
    assert result["retained_rows"] == []
    assert result["manifest"]["source_filter_rejection_counts"] == {"incomplete_bid_ask": 1}


def test_structural_shortlist_does_not_require_open_interest_volume_or_tight_spread() -> None:
    ns = _policy_namespace()
    rows, manifest = ns["build_quote_history_shortlist"](
        [_row(bid=None, ask=None, spread_pct=None)],
        bundle={"decision_date": "2026-07-13", "symbol": "SPY"},
        general_limit=100,
        requirement_limit=100,
        total_limit=200,
        multiplier=1,
    )
    assert len(rows) == 1
    assert manifest["state"] == "ready"
    assert manifest["provisional_retention_manifest"]["source_filter_pass_count"] == 1


def test_profile_and_policy_versions_are_v2() -> None:
    source = GENERATOR.read_text(encoding="utf-8")
    assert "contract_requirement_retention_v2_structural_surface" in source
    assert "eod_hourly_chain_close_window_quotes_v2_structural_surface" in source
    assert "QUOTE_SHORTLIST_MULTIPLIER = 1" in source
    assert "open_interest_is_source_hard_filter\": False" in source
    ast.parse(source)
