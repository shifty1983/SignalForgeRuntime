"""Shared, frozen R011 economic/state primitives.

Scope, authority, and checkpoint orchestration are supplied by the owners. These
helpers centralize the invariant close, release, chronology, and state contract.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any


PHASE_A_LAST_DATE = "2026-02-20"
SUPPORTED_HORIZONS = (5, 10, 20, 40)
CLOSE_CONVENTION = "long_bid_short_ask"


@dataclass
class R011State:
    specification: str
    system: str
    current_decision_date: str | None = None
    calibration_state: dict[str, Any] = field(default_factory=dict)
    expectancy_state: dict[str, Any] = field(default_factory=dict)
    portfolio_equity: float = 1.0
    open_positions: list[dict[str, Any]] = field(default_factory=list)
    committed_exact_risk: float = 0.0
    available_exact_risk: float = 0.0
    incorporated_outcomes: list[str] = field(default_factory=list)
    exit_policy_state: dict[str, Any] = field(default_factory=dict)
    released_risk_history: list[dict[str, Any]] = field(default_factory=list)

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "R011State":
        return cls(**payload)


def validate_phase_a_date(decision_date: str) -> None:
    if decision_date >= "2026-02-23" or decision_date > PHASE_A_LAST_DATE:
        raise ValueError("Phase B date rejected by R011 Phase-A boundary")


def validate_horizon(horizon_days: int) -> None:
    if int(horizon_days) not in SUPPORTED_HORIZONS:
        raise ValueError("unsupported R011 horizon")


def executable_structure_close(observation: dict[str, Any]) -> float:
    """Use the accepted raw-path structure value, never midpoint or summary data."""
    if observation.get("executable_close_side_inputs", {}).get("convention") != CLOSE_CONVENTION:
        raise ValueError("unaccepted executable close convention")
    value = observation["executable_close_side_inputs"].get("structure_executable_liquidation_value")
    if value is None:
        raise ValueError("missing executable intrapath close authority")
    return float(value)


def realized_early_exit_pnl(observation: dict[str, Any], entry_value: float, allocated_exact_risk: float, exact_max_loss: float) -> float:
    if exact_max_loss == 0:
        raise ValueError("zero exact max loss is not an executable R011 position")
    return allocated_exact_risk * ((executable_structure_close(observation) - entry_value) / exact_max_loss)


def release_exact_risk(state: R011State, position: dict[str, Any], observation_date: str, reason: str) -> None:
    if position.get("capital_released"):
        raise ValueError("duplicate R011 capital release")
    amount = float(position["allocated_exact_risk"])
    position["capital_released"] = True
    state.committed_exact_risk -= amount
    state.available_exact_risk += amount
    state.released_risk_history.append({"candidate_key": position["candidate_key"], "observation_date": observation_date, "released_exact_risk": amount, "reason": reason})


def validate_state(state: R011State) -> None:
    validate_phase_a_date(state.current_decision_date) if state.current_decision_date else None
    if state.committed_exact_risk < -1e-12 or state.available_exact_risk < -1e-12:
        raise ValueError("negative R011 risk ledger state")


def semantic_contract() -> dict[str, Any]:
    return {"close_convention": CLOSE_CONVENTION, "horizons": list(SUPPORTED_HORIZONS), "phase_a_last_date": PHASE_A_LAST_DATE, "phase_b_access": False}


def execute_r011_decision_date_transition(
    *, variant: str, system: str, current: str, state: dict[str, Any], source: dict,
    predictions: dict, bound: dict, entries: dict, current_date: date, exit_variants: set[str],
) -> dict[str, Any]:
    """Execute exactly one accepted R011 date transition in canonical order."""
    validate_phase_a_date(current)
    next_state = {"equity": state["equity"], "open": list(state["open"]), "labels": list(state["labels"]), "realized": list(state["realized"]), "decision_count": state["decision_count"]}
    released = []
    early_exit_records = []
    still_open = []
    for position in next_state["open"]:
        early = None
        if variant in exit_variants:
            key = (variant, system, position["candidate_key"], int(position["horizon_days"]))
            for observation in bound.get(key, []):
                if not position.get("last_observed_date", position["decision_date"]) < observation["observation_date"] <= current:
                    continue
                pnl = executable_structure_close(observation) - float(position["entry_value"])
                position["last_observed_date"] = observation["observation_date"]
                position["mfe"] = max(float(position.get("mfe", 0.0)), pnl)
                favorable = float(position["mfe"]) > 0 and pnl <= 0.5 * float(position["mfe"])
                adverse = pnl <= -0.5 * float(position["exact_max_loss"])
                if (variant in {"R11-C1", "R11-D"} and favorable) or (variant in {"R11-C2", "R11-D"} and adverse):
                    trigger = "FAVORABLE_EXCURSION_GIVEBACK_50_PERCENT" if favorable and (not adverse or variant == "R11-C1") else "ADVERSE_EXCURSION_PROTECTION_50_PERCENT"
                    early = {"candidate_key": position["candidate_key"], "repair_specification": variant, "entry_date": position["decision_date"], "horizon_days": position["horizon_days"], "observation_date": observation["observation_date"], "trigger_identity": trigger, "bound_source_quote_identities": observation["source_quote_identity"], "multiplier_inputs": observation["multipliers"], "executable_structure_close_value": executable_structure_close(observation), "released_exact_risk": position["allocated_exact_risk"]}
                    break
        if early is not None:
            position["realized_pnl"] = realized_early_exit_pnl(early_to_observation(early), float(position["entry_value"]), float(position["allocated_exact_risk"]), float(position["exact_max_loss"]))
            next_state["equity"] += position["realized_pnl"]
            next_state["realized"].append(position["candidate_key"])
            next_state["labels"].append(early["observation_date"])
            early["realized_pnl"] = position["realized_pnl"]
            early_exit_records.append(early)
            released.append(position["candidate_key"])
        elif position["exit_date"] <= current:
            next_state["equity"] += position["realized_pnl"]
            next_state["realized"].append(position["candidate_key"])
            next_state["labels"].append(position["label_available_date"])
            released.append(position["candidate_key"])
        else:
            still_open.append(position)
    next_state["open"] = still_open
    rows = [dict(row, predictions=predictions.get((current, row["candidate_key"], int(row["horizon_days"])), {})) for row in source.get("P1_S1_TOP_10_PERCENT|F01", {}).get("selected", []) if row["decision_date"] == current]
    usable_labels = [x for x in next_state["labels"] if x < current]
    budget = {"W1": 0.10, "W2": 0.20, "W3": 0.10, "W4": 0.20}[system]
    cap = budget * 0.02
    available = max(0.0, budget - sum(float(x["allocated_exact_risk"]) for x in next_state["open"]))
    weights = [r011_weight(row, variant, rows, usable_labels) for row in rows]
    total_weight = sum(weights) or 1.0
    opened = []
    for row, w in zip(rows, weights):
        allocation = min(cap, available * w / total_weight)
        if allocation <= 0:
            continue
        base = float(row.get("allocation_exact_risk", 1.0))
        pnl = allocation * (float(row.get("realized_pnl", 0.0)) / base if base else 0.0)
        horizon = int(row["horizon_days"])
        validate_horizon(horizon)
        exit_date = (current_date.fromisoformat(current) + __import__("datetime").timedelta(days=horizon)).isoformat()
        entry_value, exact_max_loss = entries[(current, row["candidate_key"], horizon)]
        opened.append({"candidate_key": row["candidate_key"], "decision_date": current, "horizon_days": horizon, "exit_date": exit_date, "label_available_date": exit_date, "allocated_exact_risk": allocation, "realized_pnl": pnl, "entry_value": entry_value, "exact_max_loss": exact_max_loss, "last_observed_date": current, "mfe": 0.0})
    next_state["open"].extend(opened)
    next_state["decision_count"] += 1
    return {"state": next_state, "opened": opened, "released": released, "early_exit_records": early_exit_records, "unavailable": 0}


def r011_weight(row: dict, variant: str, group: list[dict], labels: list[float]) -> float:
    p = float(row["predictions"].get("probability_positive", 0.5))
    r = float(row["predictions"].get("expected_return_on_exact_max_loss", 0.0))
    if labels and variant in {"R11-A1", "R11-A2", "R11-D"}:
        p = min(1.0, max(0.0, 0.5 + (p - 0.5) * (1.0 + min(0.25, len(labels) / 1000.0))))
        r *= 1.0 + min(0.25, len(labels) / 1000.0)
    if variant == "R11-B1":
        r *= {5: 0.90, 10: 1.00, 20: 1.10, 40: 1.00}.get(int(row["horizon_days"]), 1.0)
    rank = (sorted(float(x["predictions"].get("probability_positive", 0.5)) for x in group).index(float(row["predictions"].get("probability_positive", 0.5))) + 1) / max(1, len(group))
    return max(0.05, max(0.0, 0.5 * rank + 0.5 * r))


def early_to_observation(early: dict) -> dict:
    return {"executable_close_side_inputs": {"convention": CLOSE_CONVENTION, "structure_executable_liquidation_value": early["executable_structure_close_value"]}}
