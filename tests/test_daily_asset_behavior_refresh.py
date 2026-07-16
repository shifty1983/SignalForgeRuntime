from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from signalforge.data.asset_behavior_daily_refresh import (
    refresh_asset_behavior_for_date,
)


def _write_market(path: Path) -> None:
    rows = []
    for symbol in ("SPY", "QQQ"):
        for day_index in range(60):
            rows.append(
                {
                    "symbol": symbol,
                    "date": (
                        "2026-07-13"
                        if day_index == 59
                        else f"2026-05-{(day_index % 28) + 1:02d}"
                    ),
                    "close": 100.0 + day_index,
                    "volume": 1_000_000 + day_index,
                }
            )
    path.write_text(
        json.dumps({"rows": rows}),
        encoding="utf-8",
    )


def _builder(source, *, symbols):
    return {
        "status": "ready",
        "asset_behaviors": [
            {
                "artifact_type": "asset_behavior_result",
                "status": "ready",
                "is_ready": True,
                "symbol": symbol,
                "behavior_state": "trend_positive",
            }
            for symbol in symbols
        ],
        "asset_behavior_summary": {
            "ready_symbol_count": len(symbols),
        },
        "warning_items": [],
    }


def test_refresh_appends_and_reuses_exact_date_rows(tmp_path: Path) -> None:
    market = tmp_path / "market.json"
    asset = tmp_path / "asset.jsonl"
    output = tmp_path / "artifacts"
    _write_market(market)
    asset.write_text(
        json.dumps(
            {
                "symbol": "SPY",
                "date": "2026-07-10",
                "as_of_date": "2026-07-10",
                "behavior_state": "neutral",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = refresh_asset_behavior_for_date(
        decision_date=date(2026, 7, 13),
        market_price_path=market,
        asset_behavior_path=asset,
        output_root=output,
        builder=_builder,
    )

    assert result["is_ready"] is True
    assert result["state"] == "asset_behavior_promoted_and_verified"
    assert result["generated_symbol_count"] == 2
    assert result["postverify_symbol_count"] == 2

    rows = [json.loads(line) for line in asset.read_text().splitlines()]
    target = [row for row in rows if row.get("date") == "2026-07-13"]
    assert {row["symbol"] for row in target} == {"SPY", "QQQ"}
    assert all(row["source_price_date"] == "2026-07-13" for row in target)
    assert all(row["asset_behavior_state"] == "trend_positive" for row in target)

    reused = refresh_asset_behavior_for_date(
        decision_date=date(2026, 7, 13),
        market_price_path=market,
        asset_behavior_path=asset,
        output_root=output,
        builder=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("builder should not run for already-applied date")
        ),
    )

    assert reused["is_ready"] is True
    assert reused["state"] == "asset_behavior_already_applied_ready"
    assert reused["appended_row_count"] == 0


def test_refresh_blocks_partial_existing_date(tmp_path: Path) -> None:
    market = tmp_path / "market.json"
    asset = tmp_path / "asset.jsonl"
    _write_market(market)
    asset.write_text(
        json.dumps(
            {
                "symbol": "SPY",
                "date": "2026-07-13",
                "as_of_date": "2026-07-13",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = refresh_asset_behavior_for_date(
        decision_date=date(2026, 7, 13),
        market_price_path=market,
        asset_behavior_path=asset,
        output_root=tmp_path / "artifacts",
        builder=_builder,
    )

    assert result["is_ready"] is False
    assert "partial_existing_asset_behavior_date_collision" in result["blockers"]
