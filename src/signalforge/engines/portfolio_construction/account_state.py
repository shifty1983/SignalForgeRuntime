from __future__ import annotations

"""Validated account/open-position state for forward portfolio decisions.

This module owns the account-state contract consumed by current-decision
position sizing. It performs no broker calls and never authorizes orders.
"""

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


ACCOUNT_STATE_SCHEMA_VERSION = "signalforge_account_state.v1"
ACCOUNT_STATE_ARTIFACT_TYPE = "signalforge_account_state"
ACCOUNT_STATE_CONTRACT = "account_open_position_state"

TERMINAL_ORDER_STATUSES = {
    "cancelled",
    "canceled",
    "filled",
    "inactive",
    "rejected",
    "expired",
}


@dataclass(frozen=True)
class AccountStateContractResult:
    account_state: dict[str, Any]
    summary: dict[str, Any]


def read_json(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    with path.open("r", encoding="utf-8-sig") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object at {path}")
    return value


def write_json(path: str | Path, payload: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")


def _coerce_float(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("$", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _coerce_int(value: Any) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_symbol(value: Any) -> str | None:
    text = _clean_text(value)
    return text.upper() if text else None


def _parse_as_of(value: Any) -> tuple[str | None, str | None]:
    text = _clean_text(value)
    if not text:
        return None, None

    candidate = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None, None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)

    return parsed.isoformat().replace("+00:00", "Z"), parsed.date().isoformat()


def _canonical_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def account_state_input_template() -> dict[str, Any]:
    return {
        "account_state_id": "paper_account_YYYYMMDD",
        "as_of_utc": "2026-07-13T21:00:00Z",
        "source": {
            "source_type": "manual_paper",
            "account_id": "paper",
        },
        "currency": "USD",
        "account_metrics": {
            "net_liquidation_value": 100000.0,
            "buying_power": 100000.0,
            "available_funds": 100000.0,
        },
        "open_positions": [],
        "pending_orders": [],
    }


def _normalize_open_positions(
    values: Any,
    *,
    blockers: list[str],
    warnings: list[str],
) -> list[dict[str, Any]]:
    if not isinstance(values, list):
        blockers.append("open_positions_not_supplied_as_list")
        return []

    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for index, raw in enumerate(values, start=1):
        prefix = f"open_position_{index}"
        if not isinstance(raw, dict):
            blockers.append(f"{prefix}:not_object")
            continue

        position_id = _clean_text(raw.get("position_id"))
        symbol = _normalize_symbol(raw.get("symbol"))
        quantity = _coerce_int(raw.get("quantity"))
        maximum_loss = _coerce_float(
            raw.get("maximum_loss_dollars", raw.get("max_loss_dollars"))
        )
        status = (_clean_text(raw.get("status")) or "open").lower()
        strategy = _clean_text(raw.get("strategy"))
        regime_label = _clean_text(raw.get("regime_label"))

        if not position_id:
            blockers.append(f"{prefix}:missing_position_id")
        elif position_id in seen_ids:
            blockers.append(f"{prefix}:duplicate_position_id")
        else:
            seen_ids.add(position_id)

        if not symbol:
            blockers.append(f"{prefix}:missing_symbol")
        if quantity is None or quantity == 0:
            blockers.append(f"{prefix}:invalid_quantity")
        if maximum_loss is None or not math.isfinite(maximum_loss) or maximum_loss < 0:
            blockers.append(f"{prefix}:unknown_or_invalid_maximum_loss_dollars")

        if status not in {"open", "active"}:
            warnings.append(f"{prefix}:non_open_status:{status}")

        normalized.append(
            {
                "position_id": position_id,
                "symbol": symbol,
                "quantity": quantity,
                "status": status,
                "strategy": strategy,
                "regime_label": regime_label,
                "maximum_loss_dollars": maximum_loss,
                "risk_state": (
                    "known"
                    if maximum_loss is not None and maximum_loss >= 0
                    else "unknown"
                ),
            }
        )

    return normalized


def _normalize_pending_orders(
    values: Any,
    *,
    blockers: list[str],
    warnings: list[str],
) -> list[dict[str, Any]]:
    if not isinstance(values, list):
        blockers.append("pending_orders_not_supplied_as_list")
        return []

    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for index, raw in enumerate(values, start=1):
        prefix = f"pending_order_{index}"
        if not isinstance(raw, dict):
            blockers.append(f"{prefix}:not_object")
            continue

        order_id = _clean_text(raw.get("order_id"))
        symbol = _normalize_symbol(raw.get("symbol"))
        status = (_clean_text(raw.get("status")) or "working").lower()
        reserved_risk = _coerce_float(
            raw.get(
                "reserved_max_loss_dollars",
                raw.get("reserved_risk_dollars"),
            )
        )
        strategy = _clean_text(raw.get("strategy"))
        action = _clean_text(raw.get("action"))

        if not order_id:
            blockers.append(f"{prefix}:missing_order_id")
        elif order_id in seen_ids:
            blockers.append(f"{prefix}:duplicate_order_id")
        else:
            seen_ids.add(order_id)

        if not symbol:
            blockers.append(f"{prefix}:missing_symbol")

        if status in TERMINAL_ORDER_STATUSES:
            warnings.append(f"{prefix}:terminal_status_excluded:{status}")
            continue

        if (
            reserved_risk is None
            or not math.isfinite(reserved_risk)
            or reserved_risk < 0
        ):
            blockers.append(f"{prefix}:unknown_or_invalid_reserved_max_loss_dollars")

        normalized.append(
            {
                "order_id": order_id,
                "symbol": symbol,
                "status": status,
                "strategy": strategy,
                "action": action,
                "reserved_max_loss_dollars": reserved_risk,
                "risk_state": (
                    "known"
                    if reserved_risk is not None and reserved_risk >= 0
                    else "unknown"
                ),
            }
        )

    return normalized


def validate_account_state_payload(
    payload: dict[str, Any],
) -> AccountStateContractResult:
    if not isinstance(payload, dict):
        payload = {}

    blockers: list[str] = []
    warnings: list[str] = []

    source_payload_digest = _canonical_digest(payload)

    account_state_id = _clean_text(payload.get("account_state_id"))
    if not account_state_id:
        blockers.append("missing_account_state_id")

    as_of_utc, as_of_date = _parse_as_of(
        payload.get("as_of_utc", payload.get("as_of"))
    )
    if not as_of_utc:
        blockers.append("invalid_or_missing_as_of_utc")

    source = payload.get("source")
    if not isinstance(source, dict):
        source = {}
    source_type = _clean_text(
        source.get("source_type", payload.get("source_type"))
    )
    if not source_type:
        blockers.append("missing_source_type")

    account_id = _clean_text(source.get("account_id", payload.get("account_id")))
    currency = (_clean_text(payload.get("currency")) or "").upper()
    if not currency:
        blockers.append("missing_currency")

    metrics = payload.get("account_metrics")
    if not isinstance(metrics, dict):
        metrics = {}

    net_liquidation_value = _coerce_float(
        metrics.get(
            "net_liquidation_value",
            payload.get("net_liquidation_value"),
        )
    )
    buying_power = _coerce_float(
        metrics.get("buying_power", payload.get("buying_power"))
    )
    available_funds = _coerce_float(
        metrics.get("available_funds", payload.get("available_funds"))
    )

    if (
        net_liquidation_value is None
        or not math.isfinite(net_liquidation_value)
        or net_liquidation_value <= 0
    ):
        blockers.append("invalid_or_missing_net_liquidation_value")

    if buying_power is None or not math.isfinite(buying_power) or buying_power < 0:
        blockers.append("invalid_or_missing_buying_power")

    if (
        available_funds is None
        or not math.isfinite(available_funds)
        or available_funds < 0
    ):
        blockers.append("invalid_or_missing_available_funds")

    open_positions = _normalize_open_positions(
        payload.get("open_positions"),
        blockers=blockers,
        warnings=warnings,
    )
    pending_orders = _normalize_pending_orders(
        payload.get("pending_orders"),
        blockers=blockers,
        warnings=warnings,
    )

    existing_open_risk = sum(
        float(row["maximum_loss_dollars"] or 0.0)
        for row in open_positions
        if row.get("status") in {"open", "active"}
    )
    pending_order_reserved_risk = sum(
        float(row["reserved_max_loss_dollars"] or 0.0)
        for row in pending_orders
    )
    total_committed_risk = existing_open_risk + pending_order_reserved_risk

    risk_by_symbol: defaultdict[str, float] = defaultdict(float)
    risk_by_strategy: defaultdict[str, float] = defaultdict(float)
    risk_by_regime: defaultdict[str, float] = defaultdict(float)

    for row in open_positions:
        if row.get("status") not in {"open", "active"}:
            continue
        risk = float(row.get("maximum_loss_dollars") or 0.0)
        if row.get("symbol"):
            risk_by_symbol[str(row["symbol"])] += risk
        if row.get("strategy"):
            risk_by_strategy[str(row["strategy"])] += risk
        if row.get("regime_label"):
            risk_by_regime[str(row["regime_label"])] += risk

    for row in pending_orders:
        risk = float(row.get("reserved_max_loss_dollars") or 0.0)
        if row.get("symbol"):
            risk_by_symbol[str(row["symbol"])] += risk
        if row.get("strategy"):
            risk_by_strategy[str(row["strategy"])] += risk

    existing_open_symbols = sorted(
        {
            str(row["symbol"])
            for row in open_positions
            if row.get("symbol") and row.get("status") in {"open", "active"}
        }
    )
    pending_order_symbols = sorted(
        {str(row["symbol"]) for row in pending_orders if row.get("symbol")}
    )

    normalized = {
        "adapter_type": "account_state_contract_builder",
        "artifact_type": ACCOUNT_STATE_ARTIFACT_TYPE,
        "schema_version": ACCOUNT_STATE_SCHEMA_VERSION,
        "contract": ACCOUNT_STATE_CONTRACT,
        "account_state_id": account_state_id,
        "as_of_utc": as_of_utc,
        "as_of_date": as_of_date,
        "source": {
            "source_type": source_type,
            "account_id": account_id,
        },
        "currency": currency or None,
        "account_metrics": {
            "net_liquidation_value": net_liquidation_value,
            "buying_power": buying_power,
            "available_funds": available_funds,
        },
        "open_positions": open_positions,
        "pending_orders": pending_orders,
        "derived_risk_state": {
            "existing_open_position_count": len(
                [
                    row
                    for row in open_positions
                    if row.get("status") in {"open", "active"}
                ]
            ),
            "pending_order_count": len(pending_orders),
            "existing_open_risk_dollars": existing_open_risk,
            "pending_order_reserved_risk_dollars": pending_order_reserved_risk,
            "total_committed_risk_dollars": total_committed_risk,
            "existing_open_symbols": existing_open_symbols,
            "pending_order_symbols": pending_order_symbols,
            "risk_by_symbol_dollars": dict(sorted(risk_by_symbol.items())),
            "risk_by_strategy_dollars": dict(sorted(risk_by_strategy.items())),
            "risk_by_regime_dollars": dict(sorted(risk_by_regime.items())),
        },
        "is_ready": len(blockers) == 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "requires_manual_approval": True,
        "trade_authorization": "not_authorized_by_account_state",
        "source_payload_digest": source_payload_digest,
        "explicit_exclusions": [
            "broker_api_calls",
            "order_submission",
            "fill_reconciliation",
            "automatic_risk_estimation_for_unknown_positions",
            "automatic_trade_authorization",
        ],
    }

    summary = {
        "adapter_type": "account_state_contract_builder",
        "artifact_type": ACCOUNT_STATE_ARTIFACT_TYPE,
        "schema_version": ACCOUNT_STATE_SCHEMA_VERSION,
        "contract": ACCOUNT_STATE_CONTRACT,
        "account_state_id": account_state_id,
        "as_of_utc": as_of_utc,
        "as_of_date": as_of_date,
        "is_ready": normalized["is_ready"],
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "existing_open_position_count": normalized["derived_risk_state"][
            "existing_open_position_count"
        ],
        "pending_order_count": normalized["derived_risk_state"][
            "pending_order_count"
        ],
        "existing_open_risk_dollars": existing_open_risk,
        "pending_order_reserved_risk_dollars": pending_order_reserved_risk,
        "total_committed_risk_dollars": total_committed_risk,
        "requires_manual_approval": True,
        "trade_authorization": "not_authorized_by_account_state",
    }

    return AccountStateContractResult(account_state=normalized, summary=summary)


def build_account_state_contract(
    *,
    payload: dict[str, Any],
    output_dir: str | Path,
) -> AccountStateContractResult:
    output_dir = Path(output_dir)
    result = validate_account_state_payload(payload)

    artifact_path = output_dir / "signalforge_account_state.json"
    summary_path = output_dir / "signalforge_account_state_summary.json"

    account_state = dict(result.account_state)
    summary = dict(result.summary)
    account_state["paths"] = {
        "artifact_path": str(artifact_path),
        "summary_path": str(summary_path),
    }
    summary["paths"] = dict(account_state["paths"])

    write_json(artifact_path, account_state)
    write_json(summary_path, summary)

    return AccountStateContractResult(account_state=account_state, summary=summary)


def build_from_path(
    *,
    input_path: str | Path,
    output_dir: str | Path,
) -> AccountStateContractResult:
    return build_account_state_contract(
        payload=read_json(input_path),
        output_dir=output_dir,
    )
