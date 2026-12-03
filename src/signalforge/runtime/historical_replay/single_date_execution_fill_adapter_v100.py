from __future__ import annotations

"""Explicit-date adapter over the accepted production Execution/Fill engines.

The adapter preserves every accepted Pareto-retained candidate/horizon row.  It
does not select, rank, allocate, generate orders, or claim empirical execution
calibration.
"""

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Any, Iterable, Mapping

from signalforge.engines.execution.marketable_quoted_execution_cost_v100 import (
    structure_marketable_quote_cost,
)
from signalforge.engines.execution.paper_execution_observation_handoff_v100 import (
    build_preallocation_execution_envelope,
)
from signalforge.engines.execution.probabilistic_execution_structural_prior_v100 import (
    ReferenceSurface,
    structure_execution_prior,
)
from signalforge.engines.execution.execution_cost_dollarization_v101 import (
    dollarize_execution_costs,
)


ADAPTER_ID = "signalforge_single_date_historical_execution_fill_adapter_v100"
ADAPTER_VERSION = "1.0.0"
ROBUST_NORMAL_SCALE = 1.4826


def canonical_bytes(row: Mapping[str, Any]) -> bytes:
    return (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def _finite(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))


def _scale(values: list[float]) -> float:
    median = statistics.median(values)
    robust = statistics.median(abs(value - median) for value in values) * ROBUST_NORMAL_SCALE
    if robust > 0.0:
        return robust
    population_std = statistics.pstdev(values)
    return population_std if population_std > 0.0 else 1.0


def derive_reference_surface(physical_legs: Iterable[Mapping[str, Any]]) -> ReferenceSurface:
    spreads: list[float] = []
    log_volumes: list[float] = []
    log_open_interests: list[float] = []
    for leg in physical_legs:
        bid, ask, mid = float(leg["bid"]), float(leg["ask"]), float(leg["mid"])
        reference_price = mid if mid > 0.0 else max(ask, 1e-9)
        spreads.append((ask - bid) / reference_price)
        log_volumes.append(math.log1p(max(0.0, float(leg["volume"]))))
        log_open_interests.append(math.log1p(max(0.0, float(leg["open_interest"]))))
    if not spreads:
        raise ValueError("reference_legs_required")
    return ReferenceSurface(
        relative_spread_median=statistics.median(spreads),
        relative_spread_scale=_scale(spreads),
        log_volume_median=statistics.median(log_volumes),
        log_volume_scale=_scale(log_volumes),
        log_open_interest_median=statistics.median(log_open_interests),
        log_open_interest_scale=_scale(log_open_interests),
    )


def _compute_execution_fill_rows(
    *,
    decision_date: str,
    execution_date: str | None = None,
    retained_rows: list[dict[str, Any]],
    candidates: dict[str, dict[str, Any]],
    chain: dict[str, dict[str, Any]],
    multiplier_authority_by_contract: Mapping[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not isinstance(decision_date, str) or len(decision_date) != 10:
        raise ValueError("decision_date must be an explicit ISO date")
    legacy_same_day = execution_date is None
    execution_date = decision_date if legacy_same_day else execution_date
    if not isinstance(execution_date, str) or len(execution_date) != 10:
        raise ValueError("execution_date must be an explicit ISO date")
    if not legacy_same_day and execution_date <= decision_date:
        raise ValueError("execution_date must be strictly after decision_date")

    required_candidates = {str(row["candidate_key"]) for row in retained_rows}
    required_contracts = {
        str(leg["contract_id"])
        for candidate in candidates.values()
        for leg in candidate.get("legs", [])
    }

    structural_failures: dict[str, list[str]] = {}
    marketable_failures: dict[str, list[str]] = {}
    quoted_legs: list[dict[str, Any]] = []
    structural_reference_legs: list[dict[str, Any]] = []
    missing_required_contracts: set[str] = set()
    total_referenced_leg_count = sum(len(candidate.get("legs", [])) for candidate in candidates.values())
    for candidate_key in sorted(required_candidates):
        candidate = candidates.get(candidate_key)
        if candidate is None:
            marketable_failures[candidate_key] = ["construction_candidate_missing"]
            structural_failures[candidate_key] = ["construction_candidate_missing"]
            continue
        for index, leg in enumerate(candidate.get("legs", [])):
            leg_failures: list[str] = []
            contract_id = str(leg.get("contract_id", ""))
            quote = chain.get(contract_id)
            if quote is None:
                reason = f"market_anchor_missing:{contract_id}"
                marketable_failures.setdefault(candidate_key, []).append(reason)
                structural_failures.setdefault(candidate_key, []).append(reason)
                missing_required_contracts.add(contract_id)
                continue
            for field in ("decision_date", "observation_date", "quote_date"):
                if quote.get(field) is not None and str(quote[field])[:10] != execution_date:
                    leg_failures.append(f"market_anchor_wrong_{field}:{contract_id}")
            for field in ("quote_timestamp", "greeks_timestamp", "open_interest_timestamp"):
                if quote.get(field) is not None and str(quote[field])[:10] > execution_date:
                    leg_failures.append(f"market_anchor_future_{field}:{contract_id}")
            if any("alpaca" in str(source).lower() for source in quote.get("source_streams", {}).values()):
                leg_failures.append(f"current_alpaca_source_forbidden:{contract_id}")
            if leg_failures:
                marketable_failures.setdefault(candidate_key, []).extend(leg_failures)
                structural_failures.setdefault(candidate_key, []).extend(leg_failures)
                missing_required_contracts.add(contract_id)
                continue
            quote_fields = ("bid", "ask", "mid_price")
            if any(not _finite(quote.get(field)) for field in quote_fields):
                reason = f"marketable_quote_missing_or_nonfinite:{contract_id}"
                marketable_failures.setdefault(candidate_key, []).append(reason)
                structural_failures.setdefault(candidate_key, []).append(reason)
                missing_required_contracts.add(contract_id)
                continue

            volume_value = 0.0
            if quote.get("volume") is not None:
                if not _finite(quote.get("volume")):
                    marketable_failures.setdefault(candidate_key, []).append(f"volume_missing_or_nonfinite:{contract_id}")
                    structural_failures.setdefault(candidate_key, []).append(f"volume_missing_or_nonfinite:{contract_id}")
                    missing_required_contracts.add(contract_id)
                    continue
                volume_value = float(quote["volume"])

            open_interest_value = 0.0
            if quote.get("open_interest") is not None:
                if not _finite(quote.get("open_interest")):
                    marketable_failures.setdefault(candidate_key, []).append(f"open_interest_missing_or_nonfinite:{contract_id}")
                    structural_failures.setdefault(candidate_key, []).append(f"open_interest_missing_or_nonfinite:{contract_id}")
                    missing_required_contracts.add(contract_id)
                    continue
                open_interest_value = float(quote["open_interest"])

            physical_leg = {
                "candidate_key": candidate_key,
                "leg_index": index,
                "contract_id": contract_id,
                "action": "BUY" if str(leg["side"]).lower() == "long" else "SELL",
                "quantity": float(leg["quantity"]),
                "bid": float(quote["bid"]),
                "ask": float(quote["ask"]),
                "mid": float(quote["mid_price"]),
                "volume": volume_value,
                "open_interest": open_interest_value,
                "quote_timestamp": quote.get("quote_timestamp"),
            }
            quoted_legs.append(physical_leg)
            structural_reference_legs.append(physical_leg)

    if structural_reference_legs:
        reference = derive_reference_surface(structural_reference_legs)
    else:
        reference = ReferenceSurface(
            relative_spread_median=0.0,
            relative_spread_scale=1.0,
            log_volume_median=0.0,
            log_volume_scale=1.0,
            log_open_interest_median=0.0,
            log_open_interest_scale=1.0,
        )
    legs_by_candidate: dict[str, list[dict[str, Any]]] = {}
    for leg in quoted_legs:
        legs_by_candidate.setdefault(str(leg["candidate_key"]), []).append(leg)

    candidate_models: dict[str, dict[str, Any]] = {}
    formula_failure_count = 0
    for candidate_key in sorted(required_candidates):
        if candidate_key in marketable_failures:
            continue
        legs = sorted(legs_by_candidate.get(candidate_key, []), key=lambda row: int(row["leg_index"]))
        try:
            marketable_legs = [
                {"action": leg["action"], "quantity": leg["quantity"], "bid": leg["bid"], "ask": leg["ask"], "mid": leg["mid"]}
                for leg in legs
            ]
            marketable = structure_marketable_quote_cost(marketable_legs)
            structural = None
            if candidate_key not in structural_failures:
                prior_legs = [
                    {"bid": leg["bid"], "ask": leg["ask"], "mid": leg["mid"], "volume": leg["volume"],
                     "open_interest": leg["open_interest"], "structure_leg_quantity": leg["quantity"]}
                    for leg in legs
                ]
                structural = structure_execution_prior(prior_legs, reference=reference, allocated_structure_quantity=1.0)
            candidate_models[candidate_key] = {
                "legs": legs,
                "marketable": marketable,
                "structural": structural,
            }
        except Exception as exc:
            formula_failure_count += 1
            marketable_failures[candidate_key] = [f"production_execution_formula_failure:{type(exc).__name__}:{exc}"]
            structural_failures[candidate_key] = list(marketable_failures[candidate_key])

    output: list[dict[str, Any]] = []
    output_status_counts: Counter[str] = Counter()
    for retained in retained_rows:
        candidate_key = str(retained["candidate_key"])
        horizon = int(retained["horizon_days"])
        base = dict(retained)
        model = candidate_models.get(candidate_key)
        if model is None:
            output_status_counts["UNAVAILABLE"] += 1
            base["execution_fill"] = {
                "status": "UNAVAILABLE",
                "execution_status": "NONEXECUTABLE_D_PLUS_1" if not legacy_same_day else "UNAVAILABLE",
                "decision_date": decision_date,
                "execution_date": execution_date,
                "reasons": marketable_failures.get(candidate_key, ["production_execution_result_unavailable"]),
                "supporting_evidence_population_preserved": True,
            }
            output.append(base)
            continue

        marketable = model["marketable"]
        structural = model["structural"]
        legs = model["legs"]
        expected_pnl = float(retained["objectives"]["expected_pnl"])
        p05_pnl = float(retained["objectives"]["p05_pnl"])
        probability_profit = float(retained["objectives"]["probability_profit"])
        marketable_cost = float(marketable["marketable_quote_cost"])
        dollarized = dollarize_execution_costs(
            candidate_legs=candidates[candidate_key].get("legs", []),
            marketable_quote_cost=marketable,
            structural_execution_prior=structural,
            multiplier_authority_by_contract=multiplier_authority_by_contract,
        )
        dollar_market_cost = dollarized["marketable_quote_cost_dollars"]
        adjusted_expected = (
            expected_pnl - dollar_market_cost
            if dollar_market_cost is not None
            else None
        )
        adjusted_p05 = (
            p05_pnl - dollar_market_cost
            if dollar_market_cost is not None
            else None
        )
        handoff_legs = [
            {
                "contract_identifier": leg["contract_id"], "action": leg["action"],
                "structure_leg_quantity": leg["quantity"], "decision_bid": leg["bid"],
                "decision_ask": leg["ask"], "decision_mid": leg["mid"],
                "volume": leg["volume"], "open_interest": leg["open_interest"],
                "quote_timestamp": leg["quote_timestamp"],
            }
            for leg in legs
        ]
        envelope = build_preallocation_execution_envelope(
            candidate_key=candidate_key, forecast_horizon=horizon,
            current_operator=retained["operator_id"], symbol=retained["symbol"],
            marketable_quote_cost=marketable_cost, adjusted_expected_pnl=adjusted_expected,
            adjusted_p05_pnl=adjusted_p05, theoretical_probability_profit=probability_profit,
            legs=handoff_legs, marketable_quote_cost_unit="OPTION_PREMIUM_POINTS_TIMES_CONTRACTS",
            economic_value_status=(
                "VERIFIED_DOLLARS" if dollarized["status"] == "VERIFIED_DOLLARS"
                else "UNVALUED_MULTIPLIER_AUTHORITY"
            ),
        )
        if structural is None:
            output_status_counts["PARTIAL_UNAVAILABLE"] += 1
            base["execution_fill"] = {
                "status": "PARTIAL_UNAVAILABLE",
                "reasons": structural_failures[candidate_key],
                "decision_date": decision_date,
                "execution_date": execution_date,
                "execution_status": "NONEXECUTABLE_D_PLUS_1" if not legacy_same_day else "UNAVAILABLE",
                "model_class": "STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED",
                "marketable_quote_cost": marketable,
                "marketable_quote_cost_adjusted_expected_pnl": adjusted_expected,
                "marketable_quote_cost_adjusted_p05_pnl": adjusted_p05,
                "marketable_quote_cost_adjusted_expected_pnl_dollars": adjusted_expected,
                "marketable_quote_cost_adjusted_p05_pnl_dollars": adjusted_p05,
                "execution_cost_dollarization": dollarized,
                "theoretical_probability_profit": probability_profit,
                "probability_profit_adjustment_status": "NOT_RECOMPUTED_FROM_AGGREGATE_METRICS",
                "structural_execution_prior": None,
                "component_status": {
                    "marketable_cost": "DETERMINISTIC_QUOTED_FRICTION_COMPLETE",
                    "fill_probability": "UNAVAILABLE_REQUIRED_INPUT_MISSING",
                    "slippage": "UNAVAILABLE_REQUIRED_INPUT_MISSING",
                    "capacity": "UNAVAILABLE_REQUIRED_INPUT_MISSING",
                    "partial_fill": "UNAVAILABLE_REQUIRED_INPUT_MISSING",
                    "legging_risk": "UNAVAILABLE_REQUIRED_INPUT_MISSING",
                },
                "preallocation_observation_handoff": envelope,
                "supporting_evidence_population_preserved": True,
                "portfolio_allocation_executed": False,
                "incumbent_logic_executed": False,
                "order_generation_executed": False,
                "fill_probability_used_as_capital_relief": False,
            }
            output.append(base)
            continue
        structural_dollars = dollarized["structural_costs"]
        conditional_filled_expected = (
            expected_pnl - float(structural_dollars["expected_entry_slippage_dollars"])
            if structural_dollars.get("status") == "VERIFIED_DOLLARS"
            else None
        )
        expected_attempt = (
            float(structural["structure_full_fill_probability_independence_prior"])
            * conditional_filled_expected
            - float(structural_dollars["expected_legging_cost_proxy_dollars"])
            if conditional_filled_expected is not None
            and structural_dollars.get("status") == "VERIFIED_DOLLARS"
            else None
        )
        output_status_counts["MODELED"] += 1
        base["execution_fill"] = {
            "status": "MODELED",
            "decision_date": decision_date,
            "execution_date": execution_date,
            "execution_status": "EXECUTED_D_PLUS_1" if not legacy_same_day else "EXECUTED_SAME_DAY_LEGACY",
            "model_class": "STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED",
            "marketable_quote_cost": marketable,
            "marketable_quote_cost_adjusted_expected_pnl": adjusted_expected,
            "marketable_quote_cost_adjusted_p05_pnl": adjusted_p05,
            "marketable_quote_cost_adjusted_expected_pnl_dollars": adjusted_expected,
            "marketable_quote_cost_adjusted_p05_pnl_dollars": adjusted_p05,
            "execution_cost_dollarization": dollarized,
            "theoretical_probability_profit": probability_profit,
            "probability_profit_adjustment_status": "NOT_RECOMPUTED_FROM_AGGREGATE_METRICS",
            "structural_execution_prior": structural,
            "conditional_filled_expected_pnl_after_modeled_execution": conditional_filled_expected,
            "conditional_filled_expected_pnl_after_modeled_execution_dollars": conditional_filled_expected,
            "expected_attempt_pnl_after_modeled_execution": expected_attempt,
            "expected_attempt_pnl_after_modeled_execution_dollars": expected_attempt,
            "expected_attempt_cost_status": (
                "VERIFIED_DOLLARS" if expected_attempt is not None
                else "UNVALUED_MULTIPLIER_OR_STRUCTURAL_COST_AUTHORITY"
            ),
            "component_status": {
                "marketable_cost": "DETERMINISTIC_QUOTED_FRICTION_COMPLETE",
                "fill_probability": "STRUCTURAL_PRIOR_COMPLETE_NOT_EMPIRICAL",
                "slippage": "STRUCTURAL_PRIOR_COMPLETE_NOT_EMPIRICAL",
                "capacity": "SOFT_LIQUIDITY_PRESSURE_PRIOR_COMPLETE_NOT_HARD_DEPTH",
                "partial_fill": "STRUCTURAL_PRIOR_COMPLETE_NOT_EMPIRICAL",
                "legging_risk": "STRUCTURAL_PRIOR_COMPLETE_NOT_EMPIRICAL",
            },
            "preallocation_observation_handoff": envelope,
            "portfolio_allocation_executed": False,
            "incumbent_logic_executed": False,
            "order_generation_executed": False,
            "fill_probability_used_as_capital_relief": False,
        }
        output.append(base)

    diagnostics = {
        "retained_input_count": len(retained_rows),
        "execution_output_count": len(output),
        "unique_physical_candidate_count": len(required_candidates),
        "construction_candidate_match_count": len(candidates),
        "referenced_leg_count": total_referenced_leg_count,
        "structural_reference_eligible_leg_count": len(structural_reference_legs),
        "unique_referenced_contract_count": len(required_contracts),
        "matched_market_anchor_count": len(chain),
        "missing_construction_candidate_count": len(required_candidates - set(candidates)),
        "missing_market_anchor_count": len(missing_required_contracts),
        "missing_market_anchor_contracts": sorted(missing_required_contracts),
        "structural_input_unavailable_candidate_count": len(structural_failures),
        "production_formula_failure_count": formula_failure_count,
        "unavailable_output_count": output_status_counts["UNAVAILABLE"] + output_status_counts["PARTIAL_UNAVAILABLE"],
        "fully_unavailable_output_count": output_status_counts["UNAVAILABLE"],
        "partial_unavailable_output_count": output_status_counts["PARTIAL_UNAVAILABLE"],
        "modeled_output_count": output_status_counts["MODELED"],
        "marketable_cost_dollar_valued_output_count": sum(
            row.get("execution_fill", {}).get("execution_cost_dollarization", {}).get("marketable_quote_cost_status") == "VERIFIED_DOLLARS"
            for row in output
        ),
        "expected_attempt_dollar_valued_output_count": sum(
            row.get("execution_fill", {}).get("expected_attempt_cost_status") == "VERIFIED_DOLLARS"
            for row in output
        ),
        "unresolved_multiplier_authority_output_count": sum(
            row.get("execution_fill", {}).get("execution_cost_dollarization", {}).get("status") == "UNVALUED_MULTIPLIER_AUTHORITY"
            for row in output
        ),
        "reference_surface": {
            "relative_spread_median": reference.relative_spread_median,
            "relative_spread_scale": reference.relative_spread_scale,
            "log_volume_median": reference.log_volume_median,
            "log_volume_scale": reference.log_volume_scale,
            "log_open_interest_median": reference.log_open_interest_median,
            "log_open_interest_scale": reference.log_open_interest_scale,
        },
    }
    return output, diagnostics


def compute_execution_fill_rows(*, decision_date: str, bound_rows: list[dict[str, Any]], construction_lookup: dict[str, dict[str, Any]], option_chain_lookup: dict[str, dict[str, Any]], execution_date: str | None = None, multiplier_authority_by_contract: Mapping[str, Any] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Pure current-owner Stage-15 kernel over already parsed immutable inputs."""
    return _compute_execution_fill_rows(decision_date=decision_date, execution_date=execution_date, retained_rows=bound_rows, candidates=construction_lookup, chain=option_chain_lookup, multiplier_authority_by_contract=multiplier_authority_by_contract)


def run_single_date_execution_fill(*, decision_date: str, annotated_pareto_path: Path, construction_path: Path, option_chain_path: Path, execution_date: str | None = None, multiplier_authority_path: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """File-backed owner; loads inputs then delegates to the shared kernel."""
    retained_rows = list(iter_jsonl(annotated_pareto_path))
    required_candidates = {str(row["candidate_key"]) for row in retained_rows}
    candidates = {str(row["candidate_key"]): row for row in iter_jsonl(construction_path) if str(row.get("candidate_key")) in required_candidates}
    required_contracts = {str(leg["contract_id"]) for candidate in candidates.values() for leg in candidate.get("legs", [])}
    # Stage02 is COMPRESSED_CANONICAL.  Route compressed partitions through
    # its accepted reader once, preserving the immutable in-memory lookup
    # consumed by the pure execution/fill kernel.
    physical_date = execution_date or decision_date
    if option_chain_path.suffix == ".zst":
        from signalforge.runtime.historical_replay.historical_option_chain_adapter_v100 import read_partition

        chain_rows = read_partition(option_chain_path, physical_date)
    else:
        chain_rows = list(iter_jsonl(option_chain_path))
    chain = {str(row["contract_id"]): row for row in chain_rows if str(row.get("contract_id")) in required_contracts}
    multiplier_authority: Mapping[str, Any] | None = None
    if multiplier_authority_path is not None:
        from signalforge.runtime.historical_replay.historical_physical_multiplier_authority_v100 import (
            load_historical_multiplier_authority,
        )

        multiplier_authority = load_historical_multiplier_authority(
            multiplier_authority_path,
            required_contracts,
            allow_missing_contracts=True,
            allow_unexpected_contracts=True,
        )
    return compute_execution_fill_rows(decision_date=decision_date, execution_date=execution_date, bound_rows=retained_rows, construction_lookup=candidates, option_chain_lookup=chain, multiplier_authority_by_contract=multiplier_authority)


def rows_sha256(rows: Iterable[Mapping[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(canonical_bytes(row))
    return digest.hexdigest()


def write_rows(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    with path.open("wb") as stream:
        for row in rows:
            stream.write(canonical_bytes(row))
