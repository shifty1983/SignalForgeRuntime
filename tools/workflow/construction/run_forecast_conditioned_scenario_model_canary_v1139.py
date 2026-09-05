from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

VERSION = "1.0.139"
DAY = "2026-08-27"

V134_SUMMARY_REL = Path(
    "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/"
    "producer_native_forecast_semantic_summary_v1134.json"
)
V138_SUMMARY_REL = Path(
    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1138/"
    "market_anchored_repricing_canary_summary_v1138.json"
)
REQUEST_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "signalforge_structure_search_request_rows_v1125.jsonl"
)
CANARY_ROWS_REL = Path(
    "artifacts/current_run/04_validator_canary_mismatch_reconciliation_v1131/"
    "validator_canary_reconciled_rows_v1131.jsonl"
)
CHAIN_ROWS_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
PROB_TOL = 1e-8
MEAN_TOL = 1e-8


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: row not object")
            out.append(obj)
    return out


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def parse_date(v: Any) -> date | None:
    if v is None:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def make_input(req: dict[str, Any], sm):
    fc = req.get("forecast") or {}
    return sm.ForecastScenarioInput(
        symbol=str(req["symbol"]),
        horizon_days=int(req["horizon_days"]),
        probability_up=float(fc["probability_up"]),
        expected_return=float(fc["expected_return"]),
        expected_absolute_move=float(fc["expected_absolute_move"]),
        realized_volatility=float(fc["realized_volatility"]),
        implied_volatility_change=float(fc["implied_volatility_change"]),
        iv_realized_spread=float(fc["iv_realized_spread"]),
        skew_forecast=float(fc["skew_forecast"]),
        term_structure_forecast=float(fc["term_structure_forecast"]),
        upside_tail=float(fc["upside_tail"]),
        downside_tail=float(fc["downside_tail"]),
        drawdown_before_upside=float(fc["drawdown_before_upside"]),
    )


def validate_distribution(req: dict[str, Any], dist) -> list[str]:
    errors = []
    nodes = list(dist.nodes)

    total = sum(n.probability for n in nodes)
    p_up = sum(
        n.probability for n in nodes if n.terminal_return > 0
    )
    mean = sum(
        n.probability * n.terminal_return for n in nodes
    )

    fc = req["forecast"]

    if abs(total - 1.0) > PROB_TOL:
        errors.append(f"probability_sum:{total}")
    if abs(p_up - float(fc["probability_up"])) > PROB_TOL:
        errors.append(
            f"probability_up_mismatch:{p_up}:{fc['probability_up']}"
        )
    if abs(mean - float(fc["expected_return"])) > MEAN_TOL:
        errors.append(
            f"expected_return_mismatch:{mean}:{fc['expected_return']}"
        )
    if any(n.probability < 0 for n in nodes):
        errors.append("negative_probability")
    if not any(n.terminal_return < 0 for n in nodes):
        errors.append("missing_negative_support")
    if not any(n.terminal_return > 0 for n in nodes):
        errors.append("missing_positive_support")
    if any(n.terminal_return <= -1 for n in nodes):
        errors.append("support_return_le_minus_one")

    return errors


def event_days_for_structure(
    structure_row: dict[str, Any],
    req: dict[str, Any],
    chain_by_id: dict[str, dict[str, Any]],
) -> tuple[list[int], list[dict[str, Any]]]:
    decision = parse_date(req["decision_date"])
    horizon = int(req["horizon_days"])
    days = {0, horizon}
    events = []

    for leg in (structure_row.get("structure") or {}).get("legs") or []:
        cid = str(leg["contract_id"])
        physical = chain_by_id.get(cid)
        if physical is None:
            events.append({
                "contract_id": cid,
                "status": "missing_chain_contract",
            })
            continue

        exp = parse_date(physical.get("expiration"))
        if exp is None:
            events.append({
                "contract_id": cid,
                "status": "missing_expiration",
            })
            continue

        d = (exp - decision).days

        if 0 < d < horizon:
            days.add(d)
            status = "expiry_before_forecast_horizon"
        elif d == horizon:
            days.add(d)
            status = "expiry_at_forecast_horizon"
        elif d > horizon:
            status = "alive_after_forecast_horizon"
        else:
            status = "already_expired_or_same_day"

        events.append({
            "contract_id": cid,
            "expiration": exp.isoformat(),
            "days_forward": d,
            "status": status,
        })

    return sorted(days), events


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src = repo / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))

    from signalforge.engines.valuation import forecast_conditioned_scenarios_v100 as sm

    paths = {
        "v134": repo / V134_SUMMARY_REL,
        "v138": repo / V138_SUMMARY_REL,
        "requests": repo / REQUEST_ROWS_REL,
        "canary": repo / CANARY_ROWS_REL,
        "chain": repo / CHAIN_ROWS_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in paths.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    if read_json(paths["v134"]).get("decision") != "PRODUCER_NATIVE_FORECAST_SEMANTIC_CONTRACT_PROVEN":
        raise RuntimeError("v1.0.134 Forecast semantic contract not accepted")
    if read_json(paths["v138"]).get("decision") != "MARKET_ANCHORED_MARK_TO_MARKET_REPRICING_KERNEL_PROVEN":
        raise RuntimeError("v1.0.138 repricing kernel not accepted")

    stage_status = read_json(paths["status"])
    if stage_status.get("active_next_stage_id") != "04i_forecast_scenario_model":
        raise RuntimeError(
            "workflow/current does not identify 04i_forecast_scenario_model as active next"
        )

    requests = read_jsonl(paths["requests"])
    if len(requests) != 965:
        raise RuntimeError(f"request count {len(requests)} != 965")

    canary_rows = read_jsonl(paths["canary"])
    chain = read_jsonl(paths["chain"])
    chain_by_id = {
        str(r["contract_id"]): r
        for r in chain
        if r.get("contract_id")
    }

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- forecast-conditioned multi-time scenario model canary v1.0.139 ---")
    print(f"decision date:               {DAY}")
    print(f"engine:                      {sm.ENGINE_ID} / {sm.ENGINE_VERSION}")
    print(f"current requests:            {len(requests)}")
    print(f"Construction canary rows:    {len(canary_rows)}")
    print("distribution family:         six-node discrete maximum entropy")
    print("hard probability constraints:P(up), E[return], sum(prob)=1")
    print("expected_absolute_move:       support geometry only")
    print("Gaussian assumption:         NONE")
    print("historical expectancy:       NOT USED")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    blockers = []
    warnings = []
    distributions = []
    dist_by_request = {}
    lambda_values = []
    support_expansion_count = 0

    for req in requests:
        try:
            inp = make_input(req, sm)
            dist = sm.build_distribution(inp)
        except Exception as exc:
            blockers.append(
                f"scenario_build_failed:{req['request_id']}:{type(exc).__name__}:{exc}"
            )
            continue

        errors = validate_distribution(req, dist)
        if errors:
            blockers.append(
                f"scenario_validation_failed:{req['request_id']}:{'|'.join(errors)}"
            )
            continue

        lam = finite(dist.probability_policy.get("lambda"))
        if lam is not None:
            lambda_values.append(lam)

        if (
            dist.support_policy.get("positive_extent_expanded_for_mean_feasibility")
            or dist.support_policy.get("negative_extent_expanded_for_mean_feasibility")
        ):
            support_expansion_count += 1

        row = {
            "request_id": req["request_id"],
            "symbol": req["symbol"],
            "horizon_days": req["horizon_days"],
            "forecast": req["forecast"],
            "distribution": dist.to_dict(),
        }
        distributions.append(row)
        dist_by_request[str(req["request_id"])] = (inp, dist)

    print("--- current Forecast scenario coverage ---")
    print(f"built distributions:         {len(distributions)}/965")
    print(f"support expansions:          {support_expansion_count}")
    print(f"distribution blockers:       {len(blockers)}")
    print()

    path_rows = []
    path_errors = []
    event_relation_counts = Counter()
    early_expiry_structure_count = 0

    for structure_row in canary_rows:
        request_id = str(structure_row["request_id"])
        req = next(
            (r for r in requests if str(r["request_id"]) == request_id),
            None,
        )
        if req is None:
            path_errors.append(f"request_missing:{request_id}")
            continue

        pair = dist_by_request.get(request_id)
        if pair is None:
            path_errors.append(f"distribution_missing:{request_id}")
            continue

        inp, dist = pair
        event_days, events = event_days_for_structure(
            structure_row,
            req,
            chain_by_id,
        )

        if any(
            e.get("status") == "expiry_before_forecast_horizon"
            for e in events
        ):
            early_expiry_structure_count += 1

        for e in events:
            event_relation_counts[e["status"]] += 1

        for node in dist.nodes:
            try:
                path = sm.build_path(
                    inp,
                    dist,
                    node,
                    event_days=event_days,
                )
            except Exception as exc:
                path_errors.append(
                    f"path_failed:{structure_row['family_id']}:{request_id}:"
                    f"{node.scenario_id}:{type(exc).__name__}:{exc}"
                )
                continue

            if abs(path[0].underlying_return) > 1e-12:
                path_errors.append(
                    f"path_start_not_zero:{request_id}:{node.scenario_id}"
                )
            if (
                abs(path[-1].underlying_return - node.terminal_return)
                > 1e-10
            ):
                path_errors.append(
                    f"path_terminal_mismatch:{request_id}:{node.scenario_id}"
                )
            if any(
                p.underlying_multiplier <= 0
                or not math.isfinite(p.underlying_multiplier)
                or not math.isfinite(p.iv_level_change)
                or not math.isfinite(p.skew_coordinate)
                or not math.isfinite(p.term_structure_coordinate)
                for p in path
            ):
                path_errors.append(
                    f"path_nonfinite_or_nonpositive:{request_id}:{node.scenario_id}"
                )

            path_rows.append({
                "family_id": structure_row["family_id"],
                "request_id": request_id,
                "scenario_id": node.scenario_id,
                "scenario_probability": node.probability,
                "terminal_return": node.terminal_return,
                "event_days": event_days,
                "leg_expiry_events": events,
                "path": [
                    {
                        "scenario_id": p.scenario_id,
                        "days_forward": p.days_forward,
                        "fraction_of_horizon": p.fraction_of_horizon,
                        "underlying_return": p.underlying_return,
                        "underlying_multiplier": p.underlying_multiplier,
                        "iv_level_change": p.iv_level_change,
                        "skew_coordinate": p.skew_coordinate,
                        "term_structure_coordinate": p.term_structure_coordinate,
                        "realized_volatility_descriptor": p.realized_volatility_descriptor,
                        "iv_realized_spread_descriptor": p.iv_realized_spread_descriptor,
                    }
                    for p in path
                ],
            })

    if path_errors:
        blockers.append(
            f"multi_time_path_errors:{len(path_errors)}"
        )

    warnings.extend([
        "drawdown_anchor_timing_35pct_of_horizon_is_architecture_canary_policy_not_historically_calibrated",
        "skew_and_term_structure_are_scenario_coordinates_not_yet_bound_to_contract_level_IV",
        "realized_volatility_and_iv_realized_spread_are_carried_descriptors_not_probability_constraints",
    ])

    if blockers:
        is_ready = False
        decision = "FORECAST_CONDITIONED_SCENARIO_MODEL_CANARY_BLOCKED"
        next_gate = "RESOLVE_FORECAST_SCENARIO_MODEL_BLOCKERS"
    else:
        is_ready = True
        decision = "FORECAST_CONDITIONED_MULTI_TIME_SCENARIO_MODEL_PROVEN"
        next_gate = "BUILD_FORECAST_CONDITIONED_STRUCTURE_VALUATION_CANARY"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    dist_path = out_dir / "forecast_conditioned_scenario_distributions_v1139.jsonl"
    with dist_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in distributions:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    path_path = out_dir / "construction_canary_multi_time_scenario_paths_v1139.jsonl"
    with path_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in path_rows:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    contract = {
        "artifact_type": "signalforge_forecast_conditioned_multi_time_scenario_contract",
        "runtime_version": VERSION,
        "engine_id": sm.ENGINE_ID,
        "engine_version": sm.ENGINE_VERSION,
        "decision_date": DAY,
        "distribution_contract": {
            "support_node_count": 6,
            "support_geometry": (
                "three negative and three positive nodes; outer extents derive "
                "from producer-native move/tail/path descriptors"
            ),
            "probability_method": "maximum entropy exponential tilt",
            "hard_constraints": [
                "sum(probability)=1",
                "P(return>0)=probability_up",
                "E[return]=expected_return",
            ],
            "explicitly_not_assumed": [
                "expected_absolute_move = E[abs(return)]",
                "Gaussian return distribution",
                "historical strategy expectancy as live score",
            ],
        },
        "multi_time_path_contract": {
            "event_times": [
                "decision date",
                "any option expiration before/equal forecast horizon",
                "forecast horizon",
            ],
            "negative_paths": "monotone log-return interpolation",
            "positive_paths": (
                "piecewise log-return path through scaled drawdown_before_upside anchor"
            ),
            "drawdown_anchor_fraction": 0.35,
            "drawdown_timing_calibrated": False,
        },
        "surface_coordinate_contract": {
            "iv_level_change": "linear time fraction of implied_volatility_change",
            "skew_coordinate": "linear time fraction of skew_forecast",
            "term_structure_coordinate": "linear time fraction of term_structure_forecast",
            "contract_level_IV_binding": False,
        },
        "execution_adjustment_applied": False,
        "strategy_family_eligibility_used": False,
    }
    contract_path = out_dir / "forecast_conditioned_scenario_contract_v1139.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_forecast_conditioned_multi_time_scenario_model_canary",
        "runtime_version": VERSION,
        "engine_id": sm.ENGINE_ID,
        "engine_version": sm.ENGINE_VERSION,
        "decision_date": DAY,
        "request_count": len(requests),
        "distribution_count": len(distributions),
        "support_expansion_count": support_expansion_count,
        "construction_canary_structure_count": len(canary_rows),
        "multi_time_path_row_count": len(path_rows),
        "early_expiry_structure_count": early_expiry_structure_count,
        "leg_expiry_relation_counts": dict(event_relation_counts),
        "path_error_count": len(path_errors),
        "is_ready": is_ready,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "producer_native_forecast_semantics_used": True,
            "v1132_moment_identity_reintroduced": False,
            "Gaussian_distribution_assumed": False,
            "maximum_entropy_probability_assignment": True,
            "multi_time_paths_supported": True,
            "contract_level_surface_binding_done": False,
            "candidate_ranking_run": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "next_gate": next_gate,
        "contract": str(contract_path),
        "distributions": str(dist_path),
        "multi_time_paths": str(path_path),
        "path_errors": path_errors,
    }

    summary_path = out_dir / "forecast_conditioned_scenario_model_summary_v1139.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- multi-time canary coverage ---")
    print(f"canary structures:           {len(canary_rows)}")
    print(f"path rows:                   {len(path_rows)}")
    print(f"early-expiry structures:     {early_expiry_structure_count}")
    print(f"leg expiry relations:        {dict(event_relation_counts)}")
    print(f"path errors:                 {len(path_errors)}")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {is_ready}")
    print(f"decision:                     {decision}")
    print(f"distributions:                {len(distributions)}/965")
    print(f"support expansions:           {support_expansion_count}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                 {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"contract:                      {contract_path}")
    print(f"distributions:                 {dist_path}")
    print(f"paths:                         {path_path}")
    print(f"summary:                       {summary_path}")

    if blockers:
        raise RuntimeError(
            "Forecast-conditioned scenario model canary blocked: "
            + ",".join(blockers)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
