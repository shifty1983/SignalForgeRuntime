from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from signalforge.data.paper_account_state_daily_refresh import (
    refresh_paper_account_state_for_date,
)


def _write_state(
    path: Path,
    *,
    as_of_utc: str = "2026-07-10T21:00:00Z",
    open_positions=None,
    pending_orders=None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "account_metrics": {
                    "available_funds": 25000,
                    "buying_power": 25000,
                    "net_liquidation_value": 25000,
                },
                "account_state_id": "paper_baseline_20260710",
                "as_of_utc": as_of_utc,
                "currency": "USD",
                "open_positions": (
                    [] if open_positions is None else open_positions
                ),
                "pending_orders": (
                    [] if pending_orders is None else pending_orders
                ),
                "source": {
                    "account_id": "signalforge_paper",
                    "source_type": "manual_paper",
                },
            }
        ),
        encoding="utf-8-sig",
    )


def test_flat_account_rolls_forward_and_preserves_balances(
    tmp_path: Path,
) -> None:
    state_path = tmp_path / "current_paper_account_state.json"
    _write_state(state_path)

    result = refresh_paper_account_state_for_date(
        decision_date=date(2026, 7, 13),
        account_state_path=state_path,
        output_root=tmp_path / "artifacts",
    )

    assert result["is_ready"] is True
    assert result["state"] == (
        "paper_account_state_rolled_forward_and_verified"
    )
    assert result["rollforward_performed"] is True

    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["account_state_id"] == "paper_flat_rollforward_20260713"
    assert state["as_of_utc"] == "2026-07-13T21:00:00Z"
    assert state["open_positions"] == []
    assert state["pending_orders"] == []
    assert state["account_metrics"] == {
        "available_funds": 25000,
        "buying_power": 25000,
        "net_liquidation_value": 25000,
    }
    assert Path(result["backup_path"]).is_file()


def test_rollforward_is_idempotent_for_current_date(
    tmp_path: Path,
) -> None:
    state_path = tmp_path / "current_paper_account_state.json"
    _write_state(state_path)

    first = refresh_paper_account_state_for_date(
        decision_date=date(2026, 7, 13),
        account_state_path=state_path,
        output_root=tmp_path / "artifacts",
    )
    second = refresh_paper_account_state_for_date(
        decision_date=date(2026, 7, 13),
        account_state_path=state_path,
        output_root=tmp_path / "artifacts",
    )

    assert first["is_ready"] is True
    assert second["is_ready"] is True
    assert second["state"] == "paper_account_state_already_current"
    assert second["rollforward_performed"] is False


def test_stale_nonflat_account_requires_ledger_reconciliation(
    tmp_path: Path,
) -> None:
    state_path = tmp_path / "current_paper_account_state.json"
    _write_state(
        state_path,
        open_positions=[{"symbol": "SPY", "quantity": 1}],
    )

    result = refresh_paper_account_state_for_date(
        decision_date=date(2026, 7, 13),
        account_state_path=state_path,
        output_root=tmp_path / "artifacts",
    )

    assert result["is_ready"] is False
    assert result["state"] == "paper_account_state_refresh_failed"
    assert (
        "open_positions_require_paper_ledger_reconciliation"
        in result["blockers"]
    )

    state = json.loads(state_path.read_text(encoding="utf-8-sig"))
    assert state["as_of_utc"] == "2026-07-10T21:00:00Z"
