import json
from pathlib import Path

from signalforge.data.daily_eod_refresh_cli import (
    build_option_delta,
)
from signalforge.options_execution.option_contract_execution_features_v21 import (
    build_feature_row,
)


def _write_jsonl(
    path: Path,
    rows: list[dict],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    row,
                    sort_keys=True,
                )
                + "\n"
            )


def _source_row() -> dict:
    return {
        "underlying_symbol": "SPY",
        "quote_date": "2026-07-10",
        "option_symbol": "SPY TEST CONTRACT",
        "right": "call",
        "strike": 600.0,
        "expiration": "2026-07-17",
        "dte": 7,
        "underlying_price": 600.0,
        "bid": 1.00,
        "ask": 1.10,
        "bid_size": 10.0,
        "ask_size": 12.0,
        "last": 1.05,
        "volume": 100,
        "open_interest": 500,
        "implied_volatility": 0.20,
        "delta": 0.50,
        "gamma": 0.01,
        "theta": -0.02,
        "vega": 0.10,
        "rho": 0.01,
    }


def test_option_delta_rejects_zero_size_locked_quote(
    tmp_path: Path,
) -> None:
    valid_source = _source_row()
    canonical_row = build_feature_row(
        valid_source
    )

    canonical_path = (
        tmp_path / "canonical.jsonl"
    )
    source_path = (
        tmp_path / "source.jsonl"
    )
    output_dir = (
        tmp_path / "output"
    )

    _write_jsonl(
        canonical_path,
        [canonical_row],
    )

    degenerate_source = dict(
        valid_source
    )
    degenerate_source.update({
        "option_symbol": (
            "SPY DEGENERATE CONTRACT"
        ),
        "bid": 1.05,
        "ask": 1.05,
        "bid_size": 0.0,
        "ask_size": 0.0,
        "last": 1.05,
    })

    _write_jsonl(
        source_path,
        [degenerate_source],
    )

    summary = build_option_delta(
        source_jsonl=source_path,
        canonical_jsonl=canonical_path,
        expected_date="2026-07-10",
        output_dir=output_dir,
    )

    assert summary["is_ready"] is False
    assert summary["failure_count"] == 1

    reject_path = (
        output_dir
        / (
            "signalforge_option_contract_"
            "execution_features_v21_delta_"
            "rejects.jsonl"
        )
    )

    rejects = [
        json.loads(line)
        for line in reject_path.read_text(
            encoding="utf-8-sig"
        ).splitlines()
        if line.strip()
    ]

    assert len(rejects) == 1
    assert (
        rejects[0]["error"]
        == "degenerate_zero_size_locked_quote"
    )


def test_research_export_contains_fail_closed_guard() -> None:
    source = Path(
        "tools/quantconnect/"
        "signalforge_daily_eod_research_export_combined.py"
    ).read_text(
        encoding="utf-8"
    )

    assert (
        "degenerate_zero_size_locked_quote"
        in source
    )
    assert (
        "and not "
        "degenerate_zero_size_locked_quote"
        in source
    )
