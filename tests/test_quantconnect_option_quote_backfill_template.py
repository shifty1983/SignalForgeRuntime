from pathlib import Path


TEMPLATE = Path(
    "tools/quantconnect/"
    "signalforge_option_quote_backfill_algorithm_template.py"
)


def test_backfill_preserves_requested_canonical_option_symbol():
    source = TEMPLATE.read_text(encoding="utf-8")

    assert (
        '"option_symbol": (\n'
        '                wanted.get("option_symbol")\n'
        '                or str(contract_symbol)\n'
        "            ),"
        in source
    )


def test_backfill_materializes_history_before_contract_cleanup():
    source = TEMPLATE.read_text(encoding="utf-8")

    function_start = source.index(
        "    def _last_quote_bar("
    )

    function_end = source.index(
        "\n    def _choose_best_quote_bar(",
        function_start,
    )

    function_source = source[
        function_start:function_end
    ]

    assert "for bar in history:" in function_source
    assert "history.empty" in function_source
    assert "finally:" in function_source
    assert "self.RemoveSecurity(contract_symbol)" in function_source

    assert (
        function_source.index("for bar in history:")
        < function_source.index("finally:")
    )

    assert (
        function_source.index("history.empty")
        < function_source.index("finally:")
    )
