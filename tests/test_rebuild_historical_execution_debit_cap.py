from __future__ import annotations

import importlib.util
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "rebuild_historical_execution_debit_cap.py"
)

SPEC = importlib.util.spec_from_file_location(
    "historical_rebuild",
    SCRIPT,
)
assert SPEC is not None
assert SPEC.loader is not None

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_apply_execution_blocks_marks_only_matching_trade() -> None:
    rows = [
        {
            "trade_key": "A",
            "portfolio_usable": True,
            "portfolio_skip_reasons": [],
        },
        {
            "trade_key": "B",
            "portfolio_usable": True,
            "portfolio_skip_reasons": [],
        },
    ]
    blocked = {
        "trade_key:B": {
            "translation_states": ["valid_no_trade"],
            "translation_blockers": [
                "entry_mid_debit_above_max_pct_of_width"
            ],
            "translation_warnings": [],
        }
    }

    result = MODULE.apply_execution_blocks_to_sequence(
        rows,
        blocked,
    )

    assert result[0]["portfolio_usable"] is True
    assert result[1]["portfolio_usable"] is False
    assert (
        "execution_translation:"
        "entry_mid_debit_above_max_pct_of_width"
        in result[1]["portfolio_skip_reasons"]
    )


def test_blocked_sized_trades_ignores_skipped_sizing_rows() -> None:
    sizing_rows = [
        {
            "trade_key": "A",
            "sizing_state": "sized",
        },
        {
            "trade_key": "B",
            "sizing_state": "skipped",
        },
    ]
    translation_rows = [
        {
            "trade_key": "A",
            "translation_state": "valid_no_trade",
            "translation_blockers": ["liquidity_block"],
        },
        {
            "trade_key": "B",
            "translation_state": "valid_no_trade",
            "translation_blockers": ["other_block"],
        },
    ]

    result = MODULE.blocked_sized_trades(
        sizing_rows=sizing_rows,
        translation_rows=translation_rows,
    )

    assert set(result) == {"trade_key:A"}


def test_ready_historical_translation_is_not_blocked() -> None:
    result = MODULE.blocked_sized_trades(
        sizing_rows=[
            {
                "trade_key": "A",
                "sizing_state": "sized",
            }
        ],
        translation_rows=[
            {
                "trade_key": "A",
                "translation_state": (
                    "historical_execution_translation_ready"
                ),
                "translation_blockers": [],
            }
        ],
    )

    assert result == {}



def test_filterable_invalid_credit_max_loss_is_usable() -> None:
    usable, diagnostics = (
        MODULE.translation_usable_for_historical_filtering(
            summary={
                "is_ready": False,
                "blockers": [
                    "invalid_credit_strategy_max_loss",
                ],
            },
            rows=[
                {
                    "system_blockers": [
                        "invalid_credit_strategy_max_loss",
                    ],
                }
            ],
        )
    )

    assert usable is True
    assert diagnostics["unsupported_blockers"] == []
    assert diagnostics["unproven_summary_blockers"] == []


def test_structural_translation_blocker_remains_fatal() -> None:
    usable, diagnostics = (
        MODULE.translation_usable_for_historical_filtering(
            summary={
                "is_ready": False,
                "blockers": [
                    "missing_resolved_execution_rule",
                ],
            },
            rows=[
                {
                    "system_blockers": [
                        "missing_resolved_execution_rule",
                    ],
                }
            ],
        )
    )

    assert usable is False
    assert diagnostics["unsupported_blockers"] == [
        "missing_resolved_execution_rule",
    ]


def test_summary_blocker_must_be_proven_by_row() -> None:
    usable, diagnostics = (
        MODULE.translation_usable_for_historical_filtering(
            summary={
                "is_ready": False,
                "blockers": [
                    "invalid_credit_strategy_max_loss",
                ],
            },
            rows=[],
        )
    )

    assert usable is False
    assert diagnostics["unproven_summary_blockers"] == [
        "invalid_credit_strategy_max_loss",
    ]
