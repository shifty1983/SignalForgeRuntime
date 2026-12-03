"""Bind Stage 06 structures to their exact decision-date quote snapshot.

This adapter derives a modeled marketable-side price from observed bid/ask data.
It never represents that modeled price as an observed transaction or fill.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from signalforge.engines.execution.marketable_quoted_execution_cost_v100 import (
    structure_marketable_quote_cost,
)


ADAPTER_ID = "signalforge_stage06_decision_time_entry_basis_adapter_v100"
ADAPTER_VERSION = "1.0.0"


def quote_identity(row: Mapping[str, Any]) -> tuple[str, str, str, float] | None:
    try:
        symbol = str(row["symbol"]).strip().upper()
        expiration = str(row.get("expiration") or row.get("expiration_date"))[:10]
        right = str(row.get("right") or row.get("option_right") or "").strip().lower()
        if right in {"c", "calls"}:
            right = "call"
        elif right in {"p", "puts"}:
            right = "put"
        strike = float(row["strike"])
        if (not symbol or len(expiration) != 10 or right not in {"call", "put"}
                or not math.isfinite(strike)):
            return None
        return symbol, expiration, right, strike
    except (KeyError, TypeError, ValueError):
        return None


def physical_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_sha256(value: Mapping[str, Any]) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _consumer_leg(leg: Mapping[str, Any]) -> dict[str, Any]:
    """Translate the Stage 06 leg identity to the existing consumer's shape."""
    side = str(leg.get("side", "")).strip().lower()
    if side not in {"long", "short"}:
        raise ValueError("INVALID_LEG_SIDE")
    identity = quote_identity(leg)
    if identity is None:
        raise ValueError("INVALID_LEG_IDENTITY")
    symbol, expiration, right, strike = identity
    quantity = leg.get("quantity")
    if isinstance(quantity, bool) or not isinstance(quantity, (int, float)):
        raise ValueError("INVALID_LEG_QUANTITY")
    if not math.isfinite(float(quantity)) or float(quantity) <= 0:
        raise ValueError("INVALID_LEG_QUANTITY")
    return {
        "contract_id": f"{symbol}|{expiration}|{right}|{strike:.8f}",
        "symbol": symbol,
        "expiration": expiration,
        "right": right,
        "strike": strike,
        "quantity": float(quantity),
        "side": side,
    }


def derive_entry_basis(
    candidate: Mapping[str, Any],
    quote_rows: Iterable[Mapping[str, Any]] | Mapping[tuple[str, str, str, float], Mapping[str, Any]],
    *,
    quote_source_path: str | Path,
    quote_source_sha256: str,
) -> dict[str, Any]:
    """Return an outcome-consumer-shaped row and preserve its original candidate.

    `quote_rows` must be rows from the exact same-date historical option-chain
    source bound in candidate.provenance.option_chain_source_sha256. Any absent,
    wrong-date, stale-date, crossed, non-finite, or otherwise invalid leg quote
    leaves the candidate present with an explicit unavailable disposition.
    """
    original = deepcopy(dict(candidate))
    decision_date = str(candidate.get("decision_date") or "")[:10]
    if len(decision_date) != 10:
        raise ValueError("INVALID_DECISION_DATE")
    provenance = candidate.get("provenance")
    if not isinstance(provenance, Mapping):
        raise ValueError("MISSING_CANDIDATE_SOURCE_BINDING")
    expected_sha = str(provenance.get("option_chain_source_sha256") or "").lower()
    supplied_sha = str(quote_source_sha256).lower()
    if len(expected_sha) != 64 or supplied_sha != expected_sha:
        raise ValueError("QUOTE_SOURCE_BINDING_MISMATCH")

    source_path = str(quote_source_path)
    by_identity: dict[tuple[str, str, str, float], Mapping[str, Any]] = {}
    duplicate_identities: set[tuple[str, str, str, float]] = set()
    if isinstance(quote_rows, Mapping):
        for supplied_key, quote in quote_rows.items():
            key = quote_identity(quote)
            if key is None or tuple(supplied_key) != key:
                raise ValueError("QUOTE_INDEX_IDENTITY_MISMATCH")
            by_identity[key] = quote
    else:
        for quote in quote_rows:
            key = quote_identity(quote)
            if key is None:
                continue
            if key in by_identity:
                duplicate_identities.add(key)
            else:
                by_identity[key] = quote

    raw_legs = candidate.get("legs")
    if not isinstance(raw_legs, list) or not raw_legs:
        raise ValueError("MISSING_CANDIDATE_LEGS")
    legs = [_consumer_leg(leg) for leg in raw_legs]
    model_inputs: list[dict[str, Any]] = []
    leg_details: list[dict[str, Any]] = []
    dispositions: list[dict[str, Any]] = []
    for index, leg in enumerate(legs):
        key = quote_identity(leg)
        quote = by_identity.get(key) if key else None
        if key in duplicate_identities:
            dispositions.append({"leg_index": index, "status": "AMBIGUOUS_DUPLICATE_QUOTE_IDENTITY"})
            continue
        if quote is None:
            dispositions.append({"leg_index": index, "status": "MISSING_DECISION_DATE_QUOTE"})
            continue
        quote_dates = [
            str(quote.get(field))[:10]
            for field in ("decision_date", "observation_date", "quote_date")
            if quote.get(field) not in (None, "")
        ]
        timestamp = quote.get("quote_timestamp") or quote.get("timestamp")
        if not quote_dates or any(value != decision_date for value in quote_dates):
            dispositions.append({"leg_index": index, "status": "STALE_OR_WRONG_DATE_QUOTE"})
            continue
        if not timestamp or str(timestamp)[:10] != decision_date:
            dispositions.append({"leg_index": index, "status": "STALE_OR_WRONG_DATE_QUOTE"})
            continue
        action = "BUY" if leg["side"] == "long" else "SELL"
        model_inputs.append({
            "action": action,
            "quantity": leg["quantity"],
            "bid": quote.get("bid"),
            "ask": quote.get("ask"),
            "mid": quote.get("mid_price", quote.get("mid")),
        })
        leg_details.append({
            "leg_index": index,
            "contract_id": leg["contract_id"],
            "symbol": leg["symbol"],
            "expiration": leg["expiration"],
            "right": leg["right"],
            "strike": leg["strike"],
            "side": leg["side"],
            "action": action,
            "quantity": leg["quantity"],
            "quote_timestamp": str(timestamp),
            "quote_observation_date": decision_date,
            "quote_source_path": source_path,
            "quote_source_sha256": supplied_sha,
            "quote_row_sha256": _canonical_sha256(quote),
            "observed_bid": quote.get("bid"),
            "observed_ask": quote.get("ask"),
            "observed_mid": quote.get("mid_price", quote.get("mid")),
            "price_is_observed_transaction": False,
        })
        dispositions.append({"leg_index": index, "status": "DECISION_DATE_QUOTE_BOUND"})

    result: dict[str, Any] = {
        "adapter_id": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "entry_basis_status": "ENTRY_BASIS_UNAVAILABLE",
        "entry_basis_dispositions": dispositions,
        "quote_source_path": source_path,
        "quote_source_sha256": supplied_sha,
        "quote_evidence_kind": "OBSERVED_HISTORICAL_BID_ASK_NOT_TRANSACTION",
        "modeled_price_kind": "PRODUCTION_MARKETABLE_SIDE_PRICE",
        "actual_fill_observed": False,
        "fill_probability_modeled": False,
        "capacity_modeled": False,
        "slippage_modeled": False,
        "fee_modeled": False,
        "candidate_population_preserved": True,
        "outcome_observation_eligibility_independent": True,
        "candidate": original,
    }
    consumer_row = dict(original)
    consumer_row["construction_reference"] = {"legs": legs}
    consumer_row["execution_fill"] = {
        "status": "UNAVAILABLE",
        "execution_status": "ENTRY_BASIS_UNAVAILABLE",
        "decision_date": decision_date,
        "execution_date": decision_date,
        "reasons": [item["status"] for item in dispositions if item["status"] != "DECISION_DATE_QUOTE_BOUND"],
        "marketable_quote_cost": {"leg_detail": []},
        "supporting_evidence_population_preserved": True,
    }
    result["consumer_row"] = consumer_row
    if len(model_inputs) != len(legs):
        return result
    try:
        cost = structure_marketable_quote_cost(model_inputs)
    except (KeyError, TypeError, ValueError) as exc:
        reason = str(exc) or type(exc).__name__
        status = "CROSSED_QUOTE" if "crossed_quote" in reason else "INVALID_QUOTE"
        result["entry_basis_dispositions"] = [
            {"leg_index": i, "status": status, "reason": reason}
            for i in range(len(legs))
        ]
        consumer_row["execution_fill"]["reasons"] = [reason]
        return result

    detail_by_index = {int(row["leg_index"]): row for row in cost["leg_detail"]}
    for leg in leg_details:
        modeled = detail_by_index[leg["leg_index"]]
        leg.update({
            "bid": modeled["bid"],
            "ask": modeled["ask"],
            "mid": modeled["mid"],
            "marketable_price": modeled["marketable_price"],
            "per_unit_cost": modeled["per_unit_cost"],
            "total_cost": modeled["total_cost"],
        })
    consumer_row["execution_fill"] = {
        "status": "MODELED_MARKETABLE_SIDE_PRICE_NO_FILL_CLAIM",
        "execution_status": "DECISION_DATE_QUOTE_MODEL",
        "decision_date": decision_date,
        "execution_date": decision_date,
        "marketable_quote_cost": {**cost, "leg_detail": leg_details},
        "supporting_evidence_population_preserved": True,
    }
    result.update({
        "entry_basis_status": "MODELED_ENTRY_BASIS_AVAILABLE",
        "consumer_row": consumer_row,
    })
    return result
