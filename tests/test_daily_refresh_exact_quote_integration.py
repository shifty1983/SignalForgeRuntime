from __future__ import annotations

from pathlib import Path


EXPORTER = Path(
    "tools/quantconnect/"
    "signalforge_daily_eod_research_export_combined.py"
)
RANGE_GENERATOR = Path(
    "tools/quantconnect/"
    "generate_signalforge_daily_eod_research_range_export.py"
)
BACKFILL = Path(
    "src/signalforge/data/daily_eod_backfill_cli.py"
)
WRAPPER = Path(
    "tools/run_signalforge_daily_refresh.ps1"
)


def test_daily_export_uses_exact_contract_quote_mode() -> None:
    source = EXPORTER.read_text(encoding="utf-8")

    assert (
        'OPTION_QUOTE_EXPORT_MODE = '
        '"exact_contract_quote_bar_history_v2"'
        in source
    )
    assert "sequential_subscribe_typed_history_cleanup" in source
    assert "QuoteBar," in source
    assert "remove_security(symbol)" in source


def test_daily_export_preserves_real_one_sided_quotes() -> None:
    source = EXPORTER.read_text(encoding="utf-8")

    assert 'state = "ask_only"' in source
    assert 'state = "bid_only"' in source
    assert "collect_partial_quote_rows(" in source
    assert "partial_quote_rows" in source
    assert '"quote_resolution_state": "quote_missing"' in source


def test_daily_export_never_uses_generic_close_for_quote_sides() -> None:
    source = EXPORTER.read_text(encoding="utf-8")
    helper = source.split(
        "def _quote_history_eod_by_contract(",
        1,
    )[1].split(
        "\ndef build_raw_option_rows(",
        1,
    )[0]

    bid_region = helper.split(
        "bid = number_or_none(",
        1,
    )[1].split(
        "ask = number_or_none(",
        1,
    )[0]
    ask_region = helper.split(
        "ask = number_or_none(",
        1,
    )[1].split(
        "bid_size = number_or_none(",
        1,
    )[0]

    assert '"close"' not in bid_region.lower()
    assert '"close"' not in ask_region.lower()


def test_range_generator_pins_exact_quote_template() -> None:
    source = RANGE_GENERATOR.read_text(encoding="utf-8")

    assert "--exact-quote-template" in source
    assert "validate_exact_quote_template" in source
    assert "exact_quote_template_sha256" in source
    assert "option_quote_export_mode" in source


def test_backfill_controller_supplies_exact_quote_template() -> None:
    source = BACKFILL.read_text(encoding="utf-8")

    assert "EXACT_QUOTE_TEMPLATE" in source
    assert '"--exact-quote-template"' in source
    assert "option_quote_export_mode" in source


def test_operator_interface_remains_start_and_finish() -> None:
    source = WRAPPER.read_text(encoding="utf-8-sig")

    assert '[ValidateSet("start", "finish", "status")]' in source
    assert "exact option quote mode:" in source
