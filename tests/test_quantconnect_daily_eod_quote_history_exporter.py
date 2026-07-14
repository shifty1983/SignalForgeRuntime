import ast
from pathlib import Path


EXPORTER = Path(
    "tools/quantconnect/"
    "signalforge_daily_eod_research_export_combined.py"
)


def test_exporter_uses_contract_quote_bar_history() -> None:
    source = EXPORTER.read_text(
        encoding="utf-8"
    )

    assert (
        "def _quote_history_eod_by_contract("
        in source
    )
    assert (
        "QuoteBar,"
        in source
    )
    assert (
        "Resolution.DAILY"
        in source
    )
    tree = ast.parse(source)

    string_constants = {
        node.value
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
        )
    }

    assert (
        "quantconnect_option_universe_"
        "plus_quote_bar_history"
        in string_constants
    )


def test_exporter_does_not_use_universe_prices_as_quotes() -> None:
    source = EXPORTER.read_text(
        encoding="utf-8"
    )

    assert (
        "def merge_quote_history_into_rows("
        in source
    )

    assert (
        '"bid": None'
        in source
    )
    assert (
        '"ask": None'
        in source
    )
    assert (
        '"quote_complete": False'
        in source
    )

    tree = ast.parse(source)

    string_constants = {
        node.value
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
        )
    }

    assert (
        "quantconnect_option_universe_"
        "without_quote_history"
        in string_constants
    )
    assert (
        "quantconnect_option_universe_"
        "plus_quote_bar_history"
        in string_constants
    )

    assert (
        "quote_history_missing_count"
        in source
    )



def test_quote_history_runs_sequentially_per_contract() -> None:
    source = EXPORTER.read_text(
        encoding="utf-8"
    )

    helper_start = source.index(
        "def _quote_history_eod_by_contract("
    )

    helper_end = source.index(
        "\ndef build_raw_option_rows(",
        helper_start,
    )

    helper = source[
        helper_start:helper_end
    ]

    assert (
        "sequential_subscribe_history_cleanup"
        in helper
    )
    assert (
        "for output_key, symbol in"
        in helper
    )
    assert (
        "Resolution.MINUTE"
        in helper
    )
    assert (
        "remove_security"
        in helper
    )

    assert (
        "batch_size = 50"
        not in helper
    )
    assert (
        "batch_symbols"
        not in helper
    )

    subscription_call = helper.index(
        "add_contract("
    )

    history_call = helper.index(
        "history_method(",
        subscription_call,
    )

    cleanup_call = helper.index(
        "remove_security(",
        history_call,
    )

    assert (
        subscription_call
        < history_call
        < cleanup_call
    )

def test_quote_history_uses_dedicated_quantbook() -> None:
    source = EXPORTER.read_text(
        encoding="utf-8"
    )

    helper_start = source.index(
        "def _quote_history_eod_by_contract("
    )

    helper_end = source.index(
        "\ndef build_raw_option_rows(",
        helper_start,
    )

    helper = source[
        helper_start:helper_end
    ]

    assert "ticker: str" in helper
    assert "history_qb = QuantBook()" in helper

    assert (
        "dedicated_quantbook_explicit_history_range"
        in helper
    )

    assert "history_qb.add_equity(" in helper
    assert "history_qb.add_option(" in helper

    assert (
        '"history_quantbook_mode":'
        in helper
    )

    assert (
        "configured_through_next_day"
        not in helper
    )

    assert (
        "history_qb,"
        in helper
    )

    call_region = source[
        source.index(
            "_quote_history_eod_by_contract(",
            helper_end,
        ):
    ]

    assert "ticker=ticker" in call_region

