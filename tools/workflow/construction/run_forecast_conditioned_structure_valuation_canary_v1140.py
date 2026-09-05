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

VERSION = "1.0.140"
DAY = "2026-08-27"

V138_SUMMARY_REL = Path(
    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1138/"
    "market_anchored_repricing_canary_summary_v1138.json"
)
V139_SUMMARY_REL = Path(
    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/"
    "forecast_conditioned_scenario_model_summary_v1139.json"
)
V139_DIST_REL = Path(
    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/"
    "forecast_conditioned_scenario_distributions_v1139.jsonl"
)
V139_PATH_REL = Path(
    "artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/"
    "construction_canary_multi_time_scenario_paths_v1139.jsonl"
)
CANARY_ROWS_REL = Path(
    "artifacts/current_run/04_validator_canary_mismatch_reconciliation_v1131/"
    "validator_canary_reconciled_rows_v1131.jsonl"
)
REQUEST_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "signalforge_structure_search_request_rows_v1125.jsonl"
)
CHAIN_ROWS_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_structure_valuation_v1140"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
RISK_FREE_RATE_CANARY = 0.0
DIVIDEND_YIELD_CANARY = 0.0
CONTRACT_MULTIPLIER = 100.0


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


def first_finite(*values: Any) -> float | None:
    for raw in values:
        x = finite(raw)
        if x is not None:
            return x
    return None


def current_mark(r: dict[str, Any]) -> float | None:
    x = first_finite(
        r.get("mid_price"),
        r.get("mid"),
        r.get("mark"),
        r.get("mark_price"),
    )
    if x is not None and x >= 0:
        return x

    bid = finite(r.get("bid"))
    ask = finite(r.get("ask"))
    if bid is not None and ask is not None and bid >= 0 and ask >= bid:
        return 0.5 * (bid + ask)
    return None


def path_point_by_day(path_row: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        int(p["days_forward"]): p
        for p in path_row["path"]
    }


def intrinsic(right: str, spot: float, strike: float) -> float:
    if right == "call":
        return max(spot - strike, 0.0)
    if right == "put":
        return max(strike - spot, 0.0)
    raise ValueError(f"unsupported right: {right}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src = repo / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))

    from signalforge.engines.valuation import market_anchored_option_repricing_v100 as rp
    from signalforge.engines.valuation import forecast_conditioned_structure_valuation_v100 as sv

    paths = {
        "v138": repo / V138_SUMMARY_REL,
        "v139": repo / V139_SUMMARY_REL,
        "dists": repo / V139_DIST_REL,
        "paths": repo / V139_PATH_REL,
        "canary": repo / CANARY_ROWS_REL,
        "requests": repo / REQUEST_ROWS_REL,
        "chain": repo / CHAIN_ROWS_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in paths.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    if read_json(paths["v138"]).get("decision") != "MARKET_ANCHORED_MARK_TO_MARKET_REPRICING_KERNEL_PROVEN":
        raise RuntimeError("v1.0.138 repricer not accepted")
    if read_json(paths["v139"]).get("decision") != "FORECAST_CONDITIONED_MULTI_TIME_SCENARIO_MODEL_PROVEN":
        raise RuntimeError("v1.0.139 scenario model not accepted")

    status = read_json(paths["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active next stage is not 04j_structure_valuation")

    canary_rows = read_jsonl(paths["canary"])
    requests = {
        str(r["request_id"]): r
        for r in read_jsonl(paths["requests"])
    }
    chain = read_jsonl(paths["chain"])
    chain_by_id = {
        str(r["contract_id"]): r
        for r in chain
        if r.get("contract_id")
    }

    dist_rows = {
        str(r["request_id"]): r
        for r in read_jsonl(paths["dists"])
    }
    path_rows = read_jsonl(paths["paths"])
    path_by_key = {
        (
            str(r["family_id"]),
            str(r["request_id"]),
            str(r["scenario_id"]),
        ): r
        for r in path_rows
    }

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- forecast-conditioned multi-time structure valuation canary v1.0.140 ---")
    print(f"decision date:               {DAY}")
    print(f"validated structures:        {len(canary_rows)}")
    print(f"scenario path rows:          {len(path_rows)}")
    print("entry economics:             current physical market marks")
    print("early-expiry legs:           settle intrinsic at path expiry spot")
    print("surviving legs:              market-anchored mark-to-market at horizon")
    print("IV binding:                  current IV + scenario IV-level change")
    print("skew binding:                CARRIED / NOT APPLIED")
    print("term binding:                CARRIED / NOT APPLIED")
    print("historical expectancy:       NOT USED")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    blockers = []
    warnings = [
        "skew_forecast_coordinate_not_yet_bound_to_contract_specific_IV",
        "term_structure_forecast_coordinate_not_yet_bound_to_contract_specific_IV",
        "risk_free_rate_policy_not_locked; zero used only for canary repricing",
        "dividend_yield_policy_not_locked; zero used only for canary repricing",
        "structure_PnL_excludes_execution_costs_and_fill_probability_by_design",
    ]

    scenario_rows = []
    structure_summary_rows = []
    disposition_counts = Counter()
    iv_floor_count = 0

    for structure_row in canary_rows:
        family_id = str(structure_row["family_id"])
        request_id = str(structure_row["request_id"])
        req = requests.get(request_id)
        if req is None:
            blockers.append(f"request_missing:{request_id}")
            continue

        dist_row = dist_rows.get(request_id)
        if dist_row is None:
            blockers.append(f"distribution_missing:{request_id}")
            continue

        nodes = dist_row["distribution"]["nodes"]
        horizon = int(req["horizon_days"])
        decision = parse_date(req["decision_date"])
        current_spot = finite(req.get("spot"))
        if current_spot is None:
            blockers.append(f"request_spot_missing:{request_id}")
            continue

        structure = structure_row.get("structure") or {}
        legs = structure.get("legs") or []

        # Entry cashflow is scenario-independent.
        entry_cashflow = 0.0
        leg_static = []

        for leg in legs:
            cid = str(leg["contract_id"])
            physical = chain_by_id.get(cid)
            if physical is None:
                blockers.append(f"chain_contract_missing:{family_id}:{cid}")
                continue

            mark = current_mark(physical)
            strike = first_finite(physical.get("strike"), leg.get("strike"))
            iv = first_finite(
                physical.get("implied_volatility"),
                physical.get("iv"),
            )
            dte = first_finite(
                physical.get("dte"),
                physical.get("days_to_expiration"),
            )
            exp = parse_date(physical.get("expiration"))
            right = sv.normalize_right(
                physical.get("right")
                or physical.get("option_type")
                or leg.get("option_type")
            )
            side = sv.normalize_side(leg.get("side"))
            qty = first_finite(leg.get("quantity"))

            if any(x is None for x in (mark, strike, iv, dte, exp, qty)):
                blockers.append(
                    f"leg_static_input_missing:{family_id}:{cid}"
                )
                continue

            entry_cashflow += sv.signed_entry_cashflow(
                side=side,
                quantity=qty,
                market_mark=mark,
                multiplier=CONTRACT_MULTIPLIER,
            )

            leg_static.append({
                "contract_id": cid,
                "right": right,
                "side": side,
                "quantity": qty,
                "strike": strike,
                "current_iv": iv,
                "current_dte": dte,
                "current_market_mark": mark,
                "expiration": exp,
                "expiration_day": (exp - decision).days,
            })

        if len(leg_static) != len(legs):
            continue

        family_scenarios = []

        for node in nodes:
            scenario_id = str(node["scenario_id"])
            prob = float(node["probability"])
            path_row = path_by_key.get(
                (family_id, request_id, scenario_id)
            )
            if path_row is None:
                blockers.append(
                    f"path_missing:{family_id}:{request_id}:{scenario_id}"
                )
                continue

            points = path_point_by_day(path_row)
            horizon_point = points.get(horizon)
            if horizon_point is None:
                blockers.append(
                    f"horizon_path_point_missing:{family_id}:{scenario_id}"
                )
                continue

            leg_results = []
            future_cashflow = 0.0

            for leg in leg_static:
                exp_day = int(leg["expiration_day"])

                if exp_day <= horizon:
                    event_day = exp_day
                    event_point = points.get(event_day)
                    if event_point is None:
                        blockers.append(
                            f"expiry_path_point_missing:{family_id}:{scenario_id}:"
                            f"{leg['contract_id']}:{event_day}"
                        )
                        continue

                    spot = current_spot * float(
                        event_point["underlying_multiplier"]
                    )
                    value = intrinsic(
                        leg["right"],
                        spot,
                        leg["strike"],
                    )
                    signed = sv.signed_future_cashflow(
                        side=leg["side"],
                        quantity=leg["quantity"],
                        exit_or_settlement_value=value,
                        multiplier=CONTRACT_MULTIPLIER,
                    )
                    disposition = (
                        "settled_at_expiration"
                        if exp_day < horizon
                        else "settled_at_forecast_horizon_expiration"
                    )
                    disposition_counts[disposition] += 1

                    leg_result = sv.LegScenarioValuation(
                        contract_id=leg["contract_id"],
                        side=leg["side"],
                        quantity=leg["quantity"],
                        disposition=disposition,
                        event_day=event_day,
                        event_underlying_price=spot,
                        value_per_option=value,
                        signed_future_cashflow=signed,
                        scenario_iv_used=None,
                        iv_level_change_applied=None,
                        skew_coordinate_carried=float(
                            event_point["skew_coordinate"]
                        ),
                        term_structure_coordinate_carried=float(
                            event_point["term_structure_coordinate"]
                        ),
                    )
                else:
                    spot = current_spot * float(
                        horizon_point["underlying_multiplier"]
                    )
                    iv_level_change = float(
                        horizon_point["iv_level_change"]
                    )
                    scenario_iv = leg["current_iv"] + iv_level_change
                    if scenario_iv < 0:
                        scenario_iv = 0.0
                        iv_floor_count += 1

                    reprice = rp.market_anchored_reprice(
                        rp.RepricingInput(
                            contract_id=leg["contract_id"],
                            right=leg["right"],
                            strike=leg["strike"],
                            current_spot=current_spot,
                            current_dte=leg["current_dte"],
                            current_iv=leg["current_iv"],
                            current_market_mark=leg["current_market_mark"],
                            valuation_days_forward=horizon,
                            scenario_spot=spot,
                            scenario_iv=scenario_iv,
                            risk_free_rate=RISK_FREE_RATE_CANARY,
                            dividend_yield=DIVIDEND_YIELD_CANARY,
                        )
                    )
                    if (
                        reprice.status != "repriced"
                        or reprice.scenario_market_anchored_mark is None
                    ):
                        blockers.append(
                            f"horizon_reprice_failed:{family_id}:{scenario_id}:"
                            f"{leg['contract_id']}:{reprice.status}"
                        )
                        continue

                    value = float(reprice.scenario_market_anchored_mark)
                    signed = sv.signed_future_cashflow(
                        side=leg["side"],
                        quantity=leg["quantity"],
                        exit_or_settlement_value=value,
                        multiplier=CONTRACT_MULTIPLIER,
                    )
                    disposition = "marked_to_market_at_forecast_horizon"
                    disposition_counts[disposition] += 1

                    leg_result = sv.LegScenarioValuation(
                        contract_id=leg["contract_id"],
                        side=leg["side"],
                        quantity=leg["quantity"],
                        disposition=disposition,
                        event_day=horizon,
                        event_underlying_price=spot,
                        value_per_option=value,
                        signed_future_cashflow=signed,
                        scenario_iv_used=scenario_iv,
                        iv_level_change_applied=iv_level_change,
                        skew_coordinate_carried=float(
                            horizon_point["skew_coordinate"]
                        ),
                        term_structure_coordinate_carried=float(
                            horizon_point["term_structure_coordinate"]
                        ),
                    )

                future_cashflow += signed
                leg_results.append(leg_result)

            if len(leg_results) != len(leg_static):
                continue

            pnl = entry_cashflow + future_cashflow
            if not math.isfinite(pnl):
                blockers.append(
                    f"nonfinite_structure_pnl:{family_id}:{scenario_id}"
                )
                continue

            val = sv.StructureScenarioValuation(
                family_id=family_id,
                request_id=request_id,
                scenario_id=scenario_id,
                scenario_probability=prob,
                entry_cashflow=entry_cashflow,
                future_cashflow=future_cashflow,
                pnl=pnl,
                leg_results=tuple(leg_results),
            )
            family_scenarios.append(val)
            scenario_rows.append(val.to_dict())

        if len(family_scenarios) != len(nodes):
            blockers.append(
                f"not_all_scenarios_valued:{family_id}:"
                f"{len(family_scenarios)}/{len(nodes)}"
            )
            continue

        try:
            metrics = sv.aggregate_structure_metrics(
                family_scenarios
            )
        except Exception as exc:
            blockers.append(
                f"metric_aggregation_failed:{family_id}:"
                f"{type(exc).__name__}:{exc}"
            )
            continue

        structure_summary_rows.append({
            "family_id": family_id,
            "request_id": request_id,
            "symbol": req["symbol"],
            "horizon_days": horizon,
            "leg_count": len(leg_static),
            "entry_cashflow": entry_cashflow,
            "metrics": metrics,
            "surface_binding": {
                "iv_level_change_applied": True,
                "skew_forecast_applied": False,
                "term_structure_forecast_applied": False,
            },
        })

        print(
            f"{family_id:<24} "
            f"entry={entry_cashflow:>10.2f} "
            f"E[P&L]={metrics['expected_pnl']:>10.2f} "
            f"P(profit)={metrics['probability_profit']:.4f} "
            f"p05={metrics['p05_pnl']:>10.2f} "
            f"p95={metrics['p95_pnl']:>10.2f}",
            flush=True,
        )

    if len(structure_summary_rows) != len(canary_rows):
        blockers.append(
            f"not_all_structures_valued:"
            f"{len(structure_summary_rows)}/{len(canary_rows)}"
        )

    if len(scenario_rows) != len(canary_rows) * 6:
        blockers.append(
            f"unexpected_scenario_valuation_count:"
            f"{len(scenario_rows)}/{len(canary_rows) * 6}"
        )

    # Stage 04j is intentionally not fully complete yet because skew/term
    # contract-level surface binding remains unresolved.
    if blockers:
        is_ready = False
        decision = "MULTI_TIME_STRUCTURE_VALUATION_CANARY_BLOCKED"
        next_gate = "RESOLVE_MULTI_TIME_STRUCTURE_VALUATION_BLOCKERS"
    else:
        is_ready = True
        decision = "MULTI_TIME_STRUCTURE_VALUATION_PLUMBING_PROVEN"
        next_gate = "BIND_SKEW_TERM_SURFACE_TO_CONTRACT_LEVEL_IV"

    if iv_floor_count:
        warnings.append(
            f"scenario_IV_floor_applied_{iv_floor_count}_times"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    scenario_path = out_dir / "structure_scenario_valuations_v1140.jsonl"
    with scenario_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in scenario_rows:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    summary_rows_path = out_dir / "structure_valuation_metrics_v1140.jsonl"
    with summary_rows_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in structure_summary_rows:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    contract = {
        "artifact_type": "signalforge_forecast_conditioned_multi_time_structure_valuation_contract",
        "runtime_version": VERSION,
        "engine_id": sv.ENGINE_ID,
        "engine_version": sv.ENGINE_VERSION,
        "decision_date": DAY,
        "entry_contract": {
            "market_mark": "current physical mid/mark",
            "long": "negative entry cashflow",
            "short": "positive entry cashflow",
            "contract_multiplier": CONTRACT_MULTIPLIER,
        },
        "future_valuation_contract": {
            "leg_expiry_before_or_at_horizon": (
                "intrinsic settlement at scenario path spot on expiration day"
            ),
            "leg_alive_after_horizon": (
                "market-anchored repricing at forecast horizon"
            ),
            "scenario_iv_binding": (
                "max(0, current_contract_IV + scenario_iv_level_change)"
            ),
            "skew_forecast_binding": "not_yet_applied",
            "term_structure_forecast_binding": "not_yet_applied",
        },
        "structure_metrics": [
            "expected_pnl",
            "median_pnl",
            "probability_profit",
            "probability_loss",
            "p05_pnl",
            "p95_pnl",
            "minimum_pnl",
            "maximum_pnl",
        ],
        "explicit_exclusions": [
            "execution costs",
            "fill probability",
            "historical expectancy live ranking",
            "portfolio interactions",
        ],
        "stage_completion_status": (
            "valuation_plumbing_canary_only; surface binding refinement required"
        ),
    }
    contract_path = out_dir / "structure_valuation_contract_v1140.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_forecast_conditioned_multi_time_structure_valuation_canary",
        "runtime_version": VERSION,
        "engine_id": sv.ENGINE_ID,
        "engine_version": sv.ENGINE_VERSION,
        "decision_date": DAY,
        "structure_count_expected": len(canary_rows),
        "structure_count_valued": len(structure_summary_rows),
        "scenario_valuation_count": len(scenario_rows),
        "disposition_counts": dict(disposition_counts),
        "scenario_iv_floor_count": iv_floor_count,
        "is_ready": is_ready,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "multi_time_settlement_used": True,
            "market_anchored_repricing_used": True,
            "iv_level_change_applied": True,
            "skew_forecast_contract_binding_applied": False,
            "term_structure_contract_binding_applied": False,
            "candidate_retention_run": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "next_gate": next_gate,
        "contract": str(contract_path),
        "scenario_valuations": str(scenario_path),
        "structure_metrics": str(summary_rows_path),
    }

    summary_path = out_dir / "structure_valuation_summary_v1140.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print()
    print("--- valuation coverage compact ---")
    print(f"structures valued:            {len(structure_summary_rows)}/{len(canary_rows)}")
    print(f"scenario valuations:          {len(scenario_rows)}/{len(canary_rows) * 6}")
    print(f"leg dispositions:             {dict(disposition_counts)}")
    print(f"scenario IV floors:           {iv_floor_count}")
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {is_ready}")
    print(f"decision:                     {decision}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                 {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"contract:                      {contract_path}")
    print(f"scenario valuations:           {scenario_path}")
    print(f"structure metrics:             {summary_rows_path}")
    print(f"summary:                       {summary_path}")

    if blockers:
        raise RuntimeError(
            "Multi-time structure valuation canary blocked: "
            + ",".join(blockers)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
