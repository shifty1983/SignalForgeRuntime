from __future__ import annotations

import ast
import base64
import gzip
import importlib.util
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = (
    REPO_ROOT
    / "tools"
    / "quantconnect"
    / "generate_signalforge_daily_backtest_research_pilot.py"
)
ORIGINAL_EXPORTER = (
    REPO_ROOT
    / "tools"
    / "quantconnect"
    / "signalforge_daily_eod_research_export_combined.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "generate_daily_backtest_research_pilot",
        MODULE_PATH,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rendered_scripts():
    module = load_module()
    backtest = module.render(
        module.BACKTEST_TEMPLATE,
        replacements={
            "__RUN_DATE__": "2026-07-13",
            "__SYMBOLS__": ["SPY", "QQQ", "IWM"],
            "__OBJECT_STORE_ROOT__": "signalforge/daily",
        },
    )
    research = module.render(
        module.RESEARCH_TEMPLATE,
        replacements={
            "__RUN_DATES__": ["2026-07-13"],
            "__OBJECT_STORE_ROOT__": "signalforge/daily",
        },
    )
    return module, backtest, research


def test_rendered_scripts_preserve_exact_quote_and_transport_contract():
    _module, backtest, research = rendered_scripts()
    ast.parse(backtest)
    ast.parse(research)

    assert "self.History[" in backtest
    assert "QuoteBar" in backtest
    assert '"Bid"' in backtest
    assert '"Ask"' in backtest
    assert "zero_size_locked_quote" in backtest
    assert "crossed_quote" in backtest
    assert "ask_only" in backtest
    assert "bid_only" in backtest
    assert "underlying_eod_prices.json" in backtest
    assert "option_universe_eod.json" in backtest
    assert "option_quote_eod.json" in backtest

    assert "IPython.display" in research
    assert "<textarea" in research
    assert "html.escape(export_text)" in research
    assert "SF_BATCH_JSONL_BEGIN" in research
    assert "SF_CHUNK_JSONL_BEGIN" in research
    assert "SF_CHUNK_JSONL_END" in research
    assert "SF_BATCH_JSONL_END" in research


def test_generated_backtest_embeds_original_retention_policy():
    _module, backtest, _research = rendered_scripts()
    original = ORIGINAL_EXPORTER.read_text(encoding="utf-8")

    original_start = original.index("POLICY_VERSION =")
    original_end = original.index("\ndef number_or_none", original_start)
    original_policy = original[original_start:original_end].strip()

    generated_start = backtest.index("POLICY_VERSION =")
    generated_end = backtest.index("\ndef number_or_none", generated_start)
    generated_policy = backtest[generated_start:generated_end].strip()

    assert generated_policy == original_policy
    assert 'POLICY_VERSION = "contract_requirement_retention_v1"' in backtest
    assert "GENERAL_RETENTION_LIMIT = 100" in backtest
    assert "REQUIREMENT_RETENTION_LIMIT = 100" in backtest
    assert "TOTAL_RETENTION_LIMIT = 200" in backtest
    assert "build_quote_history_shortlist(" in backtest
    assert "retain_option_rows(" in backtest
    assert '"retain_requirement_aware_bounded_surface"' in backtest


def test_original_retention_policy_preserves_general_fallback_fill():
    _module, backtest, _research = rendered_scripts()
    start = backtest.index("POLICY_VERSION =")
    end = backtest.index("\n\ndef number_or_none", start)
    namespace = {}
    exec(
        "from collections import Counter\n"
        "from datetime import date\n"
        "from typing import Any\n"
        "import math\n\n"
        + backtest[start:end],
        namespace,
    )

    rows = []
    for index in range(150):
        strike = 80.0 + index * 0.25
        rows.append({
            "underlying_symbol": "SPY",
            "quote_date": "2026-07-13",
            "option_symbol": f"SPY TEST {index:04d}",
            "expiration": "2026-08-21",
            "right": "call" if index % 2 == 0 else "put",
            "strike": strike,
            "underlying_price": 100.0,
            "bid": 1.00,
            "ask": 1.05,
            "volume": 10 + index,
            "open_interest": 200 + index,
            "delta": 0.10 + (index % 70) / 100.0,
        })

    result = namespace["retain_option_rows"](
        rows,
        bundle={
            "symbol": "SPY",
            "decision_date": "2026-07-13",
            "strategy_contracts": [],
            "retention_requirements": [],
        },
        general_limit=100,
        requirement_limit=100,
        total_limit=200,
    )

    # The original policy reserves the first 100 slots for the general
    # selection, then fills unused requirement slots from general_ranked.
    assert len(result["retained_rows"]) == 150
    assert result["manifest"]["general_selected_count"] == 100
    assert result["manifest"]["requirement_selected_count"] == 0
    assert result["manifest"]["final_retained_count"] == 150
    assert result["manifest"]["limits"] == {
        "general_limit": 100,
        "requirement_limit": 100,
        "total_limit": 200,
    }


def test_quantconnect_clipboard_bootstrap_round_trips_under_cloud_limit():
    module, expanded_backtest, _research = rendered_scripts()
    bootstrap = module.build_quantconnect_clipboard_bootstrap(
        expanded_backtest
    )

    ast.parse(bootstrap)
    assert len(bootstrap.encode("utf-8")) < 40000
    assert "exec(gzip.decompress(base64.b64decode(" in bootstrap

    namespace = {}
    tree = ast.parse(bootstrap)
    call = tree.body[1].value
    payload = call.args[0].func.value.args[0].args[0].value
    decoded = gzip.decompress(
        base64.b64decode(payload)
    ).decode("utf-8")

    assert decoded == expanded_backtest
    assert 'POLICY_VERSION = "contract_requirement_retention_v1"' in decoded
    assert "self.History[" in decoded
    assert "QuoteBar" in decoded
