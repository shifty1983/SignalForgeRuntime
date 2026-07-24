from __future__ import annotations

from signalforge.backtesting import (
    multi_expiration_parity_engine_classification_diagnostic as diagnostic,
)


def test_candidate_column_pattern() -> None:
    assert diagnostic.CANDIDATE_COLUMN_PATTERN.search(
        "distinct_expiration_count"
    )
    assert diagnostic.CANDIDATE_COLUMN_PATTERN.search(
        "multi_expiration_flag"
    )
    assert diagnostic.CANDIDATE_COLUMN_PATTERN.search("strategy")
    assert not diagnostic.CANDIDATE_COLUMN_PATTERN.search("net_pnl")


def test_expected_selected_rows() -> None:
    assert diagnostic.EXPECTED_SELECTED_ROWS == 739_283


def test_source_excerpts_find_relevant_lines(tmp_path) -> None:
    path = tmp_path / "source.py"
    path.write_text(
        "alpha = 1\n"
        "data_state = 'multi_expiration_contract_only'\n"
        "omega = 2\n",
        encoding="utf-8",
    )
    rows, text = diagnostic._source_excerpts(path)
    assert rows
    assert "multi_expiration_contract_only" in text


def test_quote_identifier() -> None:
    assert diagnostic.quote_identifier("alpha") == '"alpha"'
    assert diagnostic.quote_identifier('a"b') == '"a""b"'


def test_no_economic_authorization() -> None:
    source = diagnostic.Path(diagnostic.__file__).read_text(
        encoding="utf-8"
    )
    assert '"economic_preflight_ready": False' in source
    assert '"native_engine_change_authorized": False' in source
