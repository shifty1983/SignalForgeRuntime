"""Event-sourced, research-only historical option portfolio state.

This adapter consumes explicit modeled events. It never creates an execution,
selects an action, or converts premium points into account cash.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo


CAPITAL_CONFIGURATION = "UNVALUED_NO_HISTORICAL_ACCOUNT_AUTHORITY"
EVENT_TYPES = {
    "ORDER_INTENT", "MODELED_ENTRY_FILL", "MODELED_NONFILL", "ORDER_CANCEL",
    "EOD_MARK", "CLOSE_ORDER_INTENT", "MODELED_CLOSE_FILL", "LIFECYCLE_UNRESOLVED",
}


class PortfolioStateError(ValueError):
    """Raised when historical simulated event evidence is invalid."""


def _json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _iso_day(value: Any, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise PortfolioStateError(f"{label}_invalid") from exc


def _physical_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class HistoricalEvent:
    event_type: str
    event_date: str
    source_calendar_id: str
    source_id: str
    source_sha256: str
    source_record_id: str
    payload: Mapping[str, Any]
    event_id: str = ""

    def canonical(self) -> dict[str, Any]:
        if self.event_type not in EVENT_TYPES:
            raise PortfolioStateError("event_type_unsupported")
        _iso_day(self.event_date, "event_date")
        if not self.source_calendar_id or not self.source_id or not self.source_record_id:
            raise PortfolioStateError("event_source_identity_required")
        if len(self.source_sha256) != 64 or any(c not in "0123456789abcdef" for c in self.source_sha256):
            raise PortfolioStateError("event_source_sha256_invalid")
        body = {
            "event_type": self.event_type,
            "event_date": self.event_date,
            "source_calendar_id": self.source_calendar_id,
            "source_id": self.source_id,
            "source_sha256": self.source_sha256,
            "source_record_id": self.source_record_id,
            "payload": dict(self.payload),
        }
        computed_id = _sha(_json(body))
        if self.event_id and self.event_id != computed_id:
            raise PortfolioStateError("event_identity_hash_mismatch")
        return {"event_id": computed_id, **body}


def make_event(event_type: str, event_date: str, source_calendar_id: str,
               source_id: str, source_sha256: str, source_record_id: str,
               payload: Mapping[str, Any]) -> dict[str, Any]:
    return HistoricalEvent(event_type, event_date, source_calendar_id, source_id,
                           source_sha256, source_record_id, payload).canonical()


def empty_state(*, as_of: str, research_capital_configuration: str = CAPITAL_CONFIGURATION) -> dict[str, Any]:
    if research_capital_configuration != CAPITAL_CONFIGURATION:
        raise PortfolioStateError("historical_account_capital_authority_not_supported")
    _iso_day(as_of, "as_of")
    return {
        "as_of": as_of,
        "research_capital_configuration": research_capital_configuration,
        "cash_usd": None,
        "exact_risk_usd": None,
        "pending_orders": {},
        "order_history": {},
        "open_positions": {},
        "unresolved_lifecycle": {},
        "premium_unit_ledger": [],
        "applied_event_ids": [],
    }


def _same_contract_legs(legs: Any) -> list[dict[str, Any]]:
    if not isinstance(legs, list) or not legs:
        raise PortfolioStateError("exact_contract_legs_required")
    result = []
    contracts = set()
    for leg in legs:
        if not isinstance(leg, Mapping):
            raise PortfolioStateError("leg_mapping_required")
        contract = str(leg.get("contract_id", ""))
        side = str(leg.get("side", "")).upper()
        try:
            qty = float(leg.get("quantity"))
        except (TypeError, ValueError) as exc:
            raise PortfolioStateError("leg_quantity_required") from exc
        if not contract or contract in contracts or side not in {"LONG", "SHORT"} or not math.isfinite(qty) or qty <= 0:
            raise PortfolioStateError("leg_identity_side_or_quantity_invalid")
        contracts.add(contract)
        result.append({"contract_id": contract, "side": side, "quantity": qty})
    return result


def apply_event(state: Mapping[str, Any], event: Mapping[str, Any]) -> dict[str, Any]:
    """Apply one immutable event; returns a new state and rejects conflicting replay."""
    ev = HistoricalEvent(
        event_type=str(event.get("event_type", "")), event_date=str(event.get("event_date", "")),
        source_calendar_id=str(event.get("source_calendar_id", "")), source_id=str(event.get("source_id", "")),
        source_sha256=str(event.get("source_sha256", "")), source_record_id=str(event.get("source_record_id", "")),
        payload=event.get("payload", {}), event_id=str(event.get("event_id", "")),
    ).canonical()
    prior_ids = list(state["applied_event_ids"])
    if ev["event_id"] in prior_ids:
        raise PortfolioStateError("duplicate_event")
    if _iso_day(ev["event_date"], "event_date") < _iso_day(state["as_of"], "state_as_of"):
        raise PortfolioStateError("event_chronology_regression")
    result = json.loads(_json(state))
    p = ev["payload"]
    kind = ev["event_type"]
    result["as_of"] = ev["event_date"]
    orders, order_history = result["pending_orders"], result["order_history"]
    positions, unresolved = result["open_positions"], result["unresolved_lifecycle"]

    if kind == "ORDER_INTENT":
        order_id = str(p.get("order_id", ""))
        decision = _iso_day(p.get("decision_date"), "decision_date")
        eligible = _iso_day(p.get("eligible_session"), "eligible_session")
        if not order_id or decision != _iso_day(ev["event_date"], "event_date") or eligible <= decision:
            raise PortfolioStateError("order_intent_identity_or_next_session_invalid")
        if order_id in order_history or order_id in positions or order_id in unresolved:
            raise PortfolioStateError("order_or_position_identity_collision")
        action = p.get("action")
        if action not in {"OPEN", "CLOSE", "REDUCE"}:
            raise PortfolioStateError("order_action_invalid")
        row = {**dict(p), "status": "PENDING", "intent_event_id": ev["event_id"]}
        if action == "OPEN":
            row["legs"] = _same_contract_legs(p.get("legs"))
        orders[order_id] = row
        order_history[order_id] = row
    elif kind in {"MODELED_ENTRY_FILL", "MODELED_NONFILL", "ORDER_CANCEL"}:
        order_id = str(p.get("order_id", ""))
        order = orders.get(order_id)
        if order is None:
            raise PortfolioStateError("order_disposition_without_pending_order")
        if p.get("actual_execution") is True:
            raise PortfolioStateError("actual_execution_not_allowed_in_historical_simulated_state")
        if kind == "MODELED_ENTRY_FILL" and order.get("action") != "OPEN":
            raise PortfolioStateError("entry_event_without_pending_open_order")
        if _iso_day(ev["event_date"], "event_date") < _iso_day(order["eligible_session"], "eligible_session"):
            raise PortfolioStateError("modeled_entry_before_eligible_session")
        if kind == "MODELED_ENTRY_FILL":
            if p.get("actual_execution") is not False:
                raise PortfolioStateError("actual_execution_not_allowed_in_historical_simulated_state")
            if p.get("candidate_key") != order.get("candidate_key") or p.get("scenario_id") != order.get("scenario_id"):
                raise PortfolioStateError("entry_fill_does_not_match_order_identity")
            if _same_contract_legs(p.get("legs")) != order.get("legs"):
                raise PortfolioStateError("entry_fill_leg_identity_mismatch")
            amount = p.get("entry_reference_premium_units")
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(float(amount)):
                raise PortfolioStateError("premium_unit_entry_reference_required")
            position_id = str(p.get("position_id", ""))
            if not position_id or position_id in positions or position_id in unresolved:
                raise PortfolioStateError("position_identity_missing_or_duplicate")
            positions[position_id] = {
                "position_id": position_id, "candidate_key": order["candidate_key"],
                "strategy_family": order.get("strategy_family"), "scenario_id": order["scenario_id"],
                "legs": order["legs"], "entry_session": ev["event_date"],
                "entry_reference_premium_units": float(amount), "entry_source_sha256": ev["source_sha256"],
                "actual_execution": False, "mark_status": "NOT_YET_OBSERVED",
            }
            result["premium_unit_ledger"].append({"event_id": ev["event_id"], "event": "MODELED_ENTRY_REFERENCE",
                                                   "position_id": position_id, "amount": float(amount),
                                                   "unit": "PREMIUM_POINTS_X_CONTRACTS"})
            del orders[order_id]
            order_history[order_id]["status"] = "MODELED_FILLED"
            order_history[order_id]["fill_event_id"] = ev["event_id"]
        else:
            disposition = "MODELED_NONFILL" if kind == "MODELED_NONFILL" else "CANCELLED"
            order["status"] = disposition
            order["disposition_event_id"] = ev["event_id"]
            order_history[order_id]["status"] = disposition
            order_history[order_id]["disposition_event_id"] = ev["event_id"]
            del orders[order_id]
    elif kind == "CLOSE_ORDER_INTENT":
        position_id = str(p.get("position_id", ""))
        order_id = str(p.get("order_id", ""))
        if position_id not in positions or not order_id or order_id in order_history:
            raise PortfolioStateError("close_intent_requires_open_position_and_unique_order")
        decision = _iso_day(ev["event_date"], "event_date")
        eligible = _iso_day(p.get("eligible_session"), "eligible_session")
        if eligible <= decision:
            raise PortfolioStateError("close_order_not_next_session_eligible")
        orders[order_id] = {**dict(p), "action": "CLOSE", "status": "PENDING", "intent_event_id": ev["event_id"]}
        order_history[order_id] = orders[order_id]
    elif kind == "MODELED_CLOSE_FILL":
        order_id, position_id = str(p.get("order_id", "")), str(p.get("position_id", ""))
        order, position = orders.get(order_id), positions.get(position_id)
        if not order or not position or order.get("position_id") != position_id:
            raise PortfolioStateError("close_fill_without_matching_pending_position")
        if p.get("actual_execution") is not False or _iso_day(ev["event_date"], "event_date") < _iso_day(order["eligible_session"], "eligible_session"):
            raise PortfolioStateError("close_fill_actual_or_premature")
        fraction = p.get("closed_fraction")
        if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not (0 < float(fraction) <= 1):
            raise PortfolioStateError("closed_fraction_invalid")
        fraction = float(fraction)
        if fraction == 1.0:
            del positions[position_id]
        else:
            for leg in position["legs"]:
                leg["quantity"] = round(leg["quantity"] * (1.0 - fraction), 12)
        del orders[order_id]
        order_history[order_id]["status"] = "MODELED_FILLED"
        order_history[order_id]["fill_event_id"] = ev["event_id"]
    elif kind == "EOD_MARK":
        position_id = str(p.get("position_id", ""))
        position = positions.get(position_id)
        if position is None or _iso_day(ev["event_date"], "event_date") <= _iso_day(position["entry_session"], "entry_session"):
            raise PortfolioStateError("mark_requires_later_session_open_position")
        if p.get("session_date") != ev["event_date"]:
            raise PortfolioStateError("mark_wrong_session")
        disposition = p.get("mark_status")
        if disposition not in {"COMPLETE_PACKAGE_MARK", "PARTIAL_PACKAGE_MARK", "NO_VALID_QUOTE", "MISSING_QUOTE"}:
            raise PortfolioStateError("mark_disposition_invalid")
        if p.get("contract_ids") != [leg["contract_id"] for leg in position["legs"]]:
            raise PortfolioStateError("mark_contract_set_mismatch")
        position["mark_status"] = disposition
        position["mark_session"] = ev["event_date"]
        position["mark_source_sha256"] = ev["source_sha256"]
        if disposition == "COMPLETE_PACKAGE_MARK":
            observations = p.get("leg_observations")
            if not isinstance(observations, list) or len(observations) != len(position["legs"]):
                raise PortfolioStateError("complete_mark_leg_observations_required")
            seen_contracts = set()
            cutoff = datetime.combine(_iso_day(ev["event_date"], "event_date"), time(15, 45), ZoneInfo("America/New_York"))
            for row in observations:
                contract = str(row.get("contract_identifier", ""))
                if contract not in {leg["contract_id"] for leg in position["legs"]} or contract in seen_contracts:
                    raise PortfolioStateError("mark_leg_contract_identity_mismatch")
                seen_contracts.add(contract)
                if row.get("observation_session") != ev["event_date"]:
                    raise PortfolioStateError("mark_leg_wrong_session")
                try:
                    quote_at = datetime.fromisoformat(str(row["quote_timestamp"]).replace("Z", "+00:00"))
                except (KeyError, ValueError) as exc:
                    raise PortfolioStateError("mark_leg_timestamp_invalid") from exc
                if quote_at.tzinfo is None or quote_at.utcoffset() is None or quote_at.astimezone(ZoneInfo("America/New_York")) > cutoff:
                    raise PortfolioStateError("mark_leg_post_cutoff_or_naive_timestamp")
                if quote_at.astimezone(ZoneInfo("America/New_York")).date() != _iso_day(ev["event_date"], "event_date"):
                    raise PortfolioStateError("mark_leg_wrong_session_timestamp")
                if len(str(row.get("source_row_sha256", ""))) != 64 or len(str(row.get("source_checkpoint_physical_sha256", ""))) != 64:
                    raise PortfolioStateError("mark_leg_source_provenance_required")
                try:
                    bid, ask, mid = float(row["bid"]), float(row["ask"]), float(row["midpoint"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise PortfolioStateError("mark_leg_quote_prices_invalid") from exc
                if not all(math.isfinite(value) for value in (bid, ask, mid)) or bid < 0 or ask < bid or not bid <= mid <= ask:
                    raise PortfolioStateError("mark_leg_quote_market_invalid")
            if seen_contracts != {leg["contract_id"] for leg in position["legs"]}:
                raise PortfolioStateError("mark_leg_contract_set_incomplete")
            position["leg_observations"] = observations
            val = p.get("midpoint_mark_premium_units")
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
                raise PortfolioStateError("complete_mark_requires_finite_premium_units")
            position["midpoint_mark_premium_units"] = float(val)
        else:
            position.pop("midpoint_mark_premium_units", None)
    elif kind == "LIFECYCLE_UNRESOLVED":
        position_id = str(p.get("position_id", ""))
        position = positions.pop(position_id, None)
        if position is None:
            raise PortfolioStateError("lifecycle_boundary_requires_open_position")
        disposition = str(p.get("disposition", ""))
        if disposition not in {"EXPIRED_NO_SETTLEMENT", "SETTLEMENT_UNAVAILABLE", "EXERCISE_ASSIGNMENT_UNRESOLVED", "ADJUSTED_CONTRACT_UNRESOLVED", "RIGHT_CENSORED"}:
            raise PortfolioStateError("lifecycle_disposition_invalid")
        position["lifecycle_disposition"] = disposition
        position["lifecycle_source_sha256"] = ev["source_sha256"]
        unresolved[position_id] = position

    result["applied_event_ids"].append(ev["event_id"])
    return result


def replay(events: Iterable[Mapping[str, Any]], *, initial_session: str,
           research_capital_configuration: str = CAPITAL_CONFIGURATION) -> dict[str, Any]:
    state = empty_state(as_of=initial_session, research_capital_configuration=research_capital_configuration)
    seen: dict[str, bytes] = {}
    canonical_events = []
    for event in events:
        canonical = HistoricalEvent(
            str(event["event_type"]), str(event["event_date"]), str(event["source_calendar_id"]),
            str(event["source_id"]), str(event["source_sha256"]), str(event["source_record_id"]),
            event["payload"], str(event.get("event_id", "")),
        ).canonical()
        body = _json(canonical)
        if canonical["event_id"] in seen:
            if seen[canonical["event_id"]] != body:
                raise PortfolioStateError("conflicting_duplicate_event")
            raise PortfolioStateError("duplicate_event")
        seen[canonical["event_id"]] = body
        state = apply_event(state, canonical)
        canonical_events.append(canonical)
    return {"state": state, "events": canonical_events, "state_sha256": _sha(_json(state)),
            "event_ledger_sha256": _sha(_json(canonical_events))}


def checkpoint_record(replay_result: Mapping[str, Any], *, checkpoint_id: str,
                      previous_checkpoint_sha256: str | None) -> dict[str, Any]:
    if not checkpoint_id:
        raise PortfolioStateError("checkpoint_id_required")
    body = {"checkpoint_id": checkpoint_id, "previous_checkpoint_sha256": previous_checkpoint_sha256,
            "state": replay_result["state"], "state_sha256": replay_result["state_sha256"],
            "event_ledger_sha256": replay_result["event_ledger_sha256"]}
    return {**body, "checkpoint_sha256": _sha(_json(body))}


def append_event_record(path: Path, event: Mapping[str, Any]) -> str:
    """Publish one immutable event record by content-derived identity."""
    canonical = HistoricalEvent(
        str(event.get("event_type", "")), str(event.get("event_date", "")),
        str(event.get("source_calendar_id", "")), str(event.get("source_id", "")),
        str(event.get("source_sha256", "")), str(event.get("source_record_id", "")),
        event.get("payload", {}), str(event.get("event_id", "")),
    ).canonical()
    path = Path(path)
    if path.stem != canonical["event_id"]:
        raise PortfolioStateError("event_record_path_identity_mismatch")
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = _json(canonical) + b"\n"
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with temp.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp, path)
        except FileExistsError as exc:
            if path.read_bytes() != encoded:
                raise PortfolioStateError("event_record_conflicting_duplicate") from exc
        except OSError as exc:
            if path.exists():
                if path.read_bytes() != encoded:
                    raise PortfolioStateError("event_record_conflicting_duplicate") from exc
            else:
                raise PortfolioStateError("atomic_noreplace_event_publication_unsupported") from exc
        return _sha(encoded)
    finally:
        temp.unlink(missing_ok=True)


def simulated_snapshot(state: Mapping[str, Any], *, snapshot_id: str, as_of_timestamp: str) -> dict[str, Any]:
    """Build the existing incumbent validator's SIMULATED snapshot shape.

    Modeled state is deliberately labeled SIMULATED; no actual broker order or
    execution rows are generated by this adapter.
    """
    if not snapshot_id or not as_of_timestamp:
        raise PortfolioStateError("snapshot_identity_and_asof_required")
    positions = []
    for pos in state["open_positions"].values():
        positions.append({
            "position_id": pos["position_id"],
            "symbol": str(pos["legs"][0]["contract_id"]).split("|", 1)[0],
            "structure_quantity": 1,
            "legs": [{
                "contract_identifier": leg["contract_id"],
                "side": leg["side"],
                "structure_leg_quantity": leg["quantity"],
            } for leg in pos["legs"]],
        })
    return {
        "artifact_type": "signalforge_current_incumbent_positions_snapshot_v100",
        "schema_version": "1.0.0",
        "snapshot_id": snapshot_id,
        "as_of_timestamp": as_of_timestamp,
        "environment": "SIMULATED",
        "source_system": "historical_event_sourced_research_adapter_v100",
        "positions": positions,
    }


def append_checkpoint(path: Path, checkpoint: Mapping[str, Any]) -> None:
    """Atomically create a checkpoint file; never replace existing evidence."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {key: value for key, value in checkpoint.items() if key != "checkpoint_sha256"}
    if checkpoint.get("checkpoint_sha256") != _sha(_json(body)):
        raise PortfolioStateError("checkpoint_hash_invalid")
    if checkpoint.get("state_sha256") != _sha(_json(checkpoint.get("state"))):
        raise PortfolioStateError("checkpoint_state_hash_invalid")
    encoded = _json(checkpoint) + b"\n"
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with temp.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp, path)
        except FileExistsError as exc:
            if path.read_bytes() != encoded:
                raise PortfolioStateError("checkpoint_conflicting_duplicate") from exc
        except OSError as exc:
            if path.exists():
                if path.read_bytes() != encoded:
                    raise PortfolioStateError("checkpoint_conflicting_duplicate") from exc
            else:
                raise PortfolioStateError("atomic_noreplace_checkpoint_publication_unsupported") from exc
        if temp is not None:
            temp.unlink(missing_ok=True)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
