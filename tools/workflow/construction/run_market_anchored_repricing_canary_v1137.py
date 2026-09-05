from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.137"
DAY = "2026-08-27"

V134_SUMMARY_REL = Path(
    "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/"
    "producer_native_forecast_semantic_summary_v1134.json"
)
V135_SUMMARY_REL = Path(
    "artifacts/current_run/04_horizon_repricing_api_canary_v1135/"
    "horizon_repricing_api_canary_summary_v1135.json"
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
WORKFLOW_REL = Path("workflow/current/signalforge_current_workflow.json")

OUT_DIR_REL = Path(
    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1137"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

RATE_CANARY = 0.0
DIVIDEND_CANARY = 0.0

BASELINE_TOL = 1e-10
MONO_TOL = 1e-10


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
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


def right_token(v: Any) -> str:
    s = str(v).strip().lower()
    if s in {"c", "call"}:
        return "call"
    if s in {"p", "put"}:
        return "put"
    return s


def mid_from_chain(r: dict[str, Any]) -> float | None:
    for key in ("mid_price", "mid", "mark", "mark_price"):
        x = finite(r.get(key))
        if x is not None and x >= 0:
            return x
    bid = finite(r.get("bid"))
    ask = finite(r.get("ask"))
    if bid is not None and ask is not None and bid >= 0 and ask >= bid:
        return 0.5 * (bid + ask)
    return None


def synthetic_kernel_tests(engine_mod) -> dict[str, Any]:
    bsm = engine_mod.black_scholes_merton_price
    IV = 0.25
    T = 45 / 365.0

    checks = []

    call_low_k = bsm(
        right="call", spot=100, strike=90, time_years=T,
        volatility=IV, risk_free_rate=0, dividend_yield=0
    )
    call_high_k = bsm(
        right="call", spot=100, strike=110, time_years=T,
        volatility=IV, risk_free_rate=0, dividend_yield=0
    )
    checks.append(("call_decreases_with_strike", call_low_k > call_high_k))

    put_low_k = bsm(
        right="put", spot=100, strike=90, time_years=T,
        volatility=IV, risk_free_rate=0, dividend_yield=0
    )
    put_high_k = bsm(
        right="put", spot=100, strike=110, time_years=T,
        volatility=IV, risk_free_rate=0, dividend_yield=0
    )
    checks.append(("put_increases_with_strike", put_high_k > put_low_k))

    call_low_iv = bsm(
        right="call", spot=100, strike=100, time_years=T,
        volatility=0.10, risk_free_rate=0, dividend_yield=0
    )
    call_high_iv = bsm(
        right="call", spot=100, strike=100, time_years=T,
        volatility=0.50, risk_free_rate=0, dividend_yield=0
    )
    checks.append(("call_non_decreasing_with_iv", call_high_iv >= call_low_iv))

    put_low_iv = bsm(
        right="put", spot=100, strike=100, time_years=T,
        volatility=0.10, risk_free_rate=0, dividend_yield=0
    )
    put_high_iv = bsm(
        right="put", spot=100, strike=100, time_years=T,
        volatility=0.50, risk_free_rate=0, dividend_yield=0
    )
    checks.append(("put_non_decreasing_with_iv", put_high_iv >= put_low_iv))

    return {
        "checks": [{"name": n, "passed": bool(ok)} for n, ok in checks],
        "passed": all(ok for _, ok in checks),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src = repo / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))

    from signalforge.engines.valuation import market_anchored_option_repricing_v100 as rp

    paths = {
        "v134": repo / V134_SUMMARY_REL,
        "v135": repo / V135_SUMMARY_REL,
        "canary": repo / CANARY_ROWS_REL,
        "requests": repo / REQUEST_ROWS_REL,
        "chain": repo / CHAIN_ROWS_REL,
        "workflow": repo / WORKFLOW_REL,
    }
    for label, p in paths.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v134 = read_json(paths["v134"])
    v135 = read_json(paths["v135"])
    workflow = read_json(paths["workflow"])

    if v134.get("decision") != "PRODUCER_NATIVE_FORECAST_SEMANTIC_CONTRACT_PROVEN":
        raise RuntimeError("v1.0.134 semantic contract not accepted")
    if v135.get("decision") != "NO_USABLE_CORE_HORIZON_REPRICER_PROVEN":
        raise RuntimeError("v1.0.135 did not prove the repricer capability gap")

    prohibited = workflow.get("prohibited_drift") or []
    if not any("Strategy Family Eligibility" in x for x in prohibited):
        raise RuntimeError("workflow/current drift guard not found")

    canary_rows = read_jsonl(paths["canary"])
    requests = {
        str(r["request_id"]): r for r in read_jsonl(paths["requests"])
    }
    chain = read_jsonl(paths["chain"])
    chain_by_id = {
        str(r["contract_id"]): r
        for r in chain
        if r.get("contract_id")
    }

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    post_reserve = free_gib - DISK_RESERVE_GIB
    if post_reserve < DISK_FLOOR_GIB:
        raise RuntimeError(
            f"disk safety failed: free={free_gib:.2f} "
            f"post_reserve={post_reserve:.2f} floor={DISK_FLOOR_GIB:.2f}"
        )

    print("--- market-anchored mark-to-market repricing kernel canary v1.0.137 ---")
    print(f"decision date:               {DAY}")
    print(f"engine:                      {rp.ENGINE_ID} / {rp.ENGINE_VERSION}")
    print(f"validated structures:        {len(canary_rows)}")
    print(f"current chain contracts:     {len(chain):,}")
    print("baseline market anchor:      current physical mid")
    print("change kernel:               Black-Scholes-Merton")
    print(f"canary rate:                 {RATE_CANARY}")
    print(f"canary dividend yield:       {DIVIDEND_CANARY}")
    print("production scenario model:   NOT BUILT")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    synthetic = synthetic_kernel_tests(rp)
    print("--- synthetic kernel checks ---")
    for c in synthetic["checks"]:
        print(f"{c['name']:<38} passed={c['passed']}")
    print()

    blockers = []
    warnings = []

    if not synthetic["passed"]:
        blockers.append("synthetic_pricing_kernel_checks_failed")

    leg_results = []
    structure_results = []
    baseline_errors = []
    scenario_failures = []
    missing_inputs = []
    settlement_required_count = 0

    for structure_row in canary_rows:
        family_id = str(structure_row["family_id"])
        request_id = str(structure_row["request_id"])
        req = requests.get(request_id)
        if req is None:
            blockers.append(f"request_missing:{request_id}")
            continue

        structure = structure_row.get("structure") or {}
        legs = structure.get("legs") or []
        family_leg_results = []

        for leg in legs:
            cid = str(leg.get("contract_id"))
            physical = chain_by_id.get(cid)
            if physical is None:
                missing_inputs.append({
                    "family_id": family_id,
                    "request_id": request_id,
                    "contract_id": cid,
                    "reason": "contract_missing_from_current_chain",
                })
                continue

            right = right_token(
                physical.get("right")
                or physical.get("option_type")
                or leg.get("option_type")
            )
            strike = finite(physical.get("strike") or leg.get("strike"))
            spot = finite(physical.get("underlying_price"))
            dte = finite(physical.get("dte"))
            iv = finite(
                physical.get("implied_volatility")
                or physical.get("iv")
            )
            mark = mid_from_chain(physical)

            required = {
                "strike": strike,
                "spot": spot,
                "dte": dte,
                "iv": iv,
                "mark": mark,
            }
            if right not in {"call", "put"} or any(v is None for v in required.values()):
                missing_inputs.append({
                    "family_id": family_id,
                    "request_id": request_id,
                    "contract_id": cid,
                    "right": right,
                    "inputs": required,
                    "reason": "repricing_input_missing_or_invalid",
                })
                continue

            baseline = rp.market_anchored_reprice(
                rp.RepricingInput(
                    contract_id=cid,
                    right=right,
                    strike=strike,
                    current_spot=spot,
                    current_dte=dte,
                    current_iv=iv,
                    current_market_mark=mark,
                    valuation_days_forward=0.0,
                    scenario_spot=spot,
                    scenario_iv=iv,
                    risk_free_rate=RATE_CANARY,
                    dividend_yield=DIVIDEND_CANARY,
                )
            )

            if baseline.status != "repriced":
                scenario_failures.append({
                    "contract_id": cid,
                    "case": "baseline",
                    "status": baseline.status,
                })
                continue

            anchor_error = abs(
                float(baseline.scenario_market_anchored_mark) - mark
            )
            baseline_errors.append(anchor_error)
            if anchor_error > BASELINE_TOL:
                blockers.append(
                    f"baseline_anchor_error:{cid}:{anchor_error}"
                )

            move = 0.05
            up_spot = spot * (1.0 + move)
            down_spot = spot * (1.0 - move)
            iv_up = max(iv * 1.25, iv + 0.01)
            iv_down = max(iv * 0.75, 1e-6)
            forward_days = min(5.0, max(dte, 0.0))

            cases = {}

            for label, s_spot, s_iv, days in (
                ("spot_up", up_spot, iv, 0.0),
                ("spot_down", down_spot, iv, 0.0),
                ("iv_up", spot, iv_up, 0.0),
                ("iv_down", spot, iv_down, 0.0),
                ("time_forward", spot, iv, forward_days),
            ):
                res = rp.market_anchored_reprice(
                    rp.RepricingInput(
                        contract_id=cid,
                        right=right,
                        strike=strike,
                        current_spot=spot,
                        current_dte=dte,
                        current_iv=iv,
                        current_market_mark=mark,
                        valuation_days_forward=days,
                        scenario_spot=s_spot,
                        scenario_iv=s_iv,
                        risk_free_rate=RATE_CANARY,
                        dividend_yield=DIVIDEND_CANARY,
                    )
                )
                cases[label] = res.to_dict()

                if res.status == "expired_before_valuation_time":
                    settlement_required_count += 1
                elif (
                    res.status != "repriced"
                    or res.scenario_market_anchored_mark is None
                    or not math.isfinite(res.scenario_market_anchored_mark)
                    or res.scenario_market_anchored_mark < 0
                ):
                    scenario_failures.append({
                        "contract_id": cid,
                        "case": label,
                        "result": res.to_dict(),
                    })

            # Monotonicity of the market-anchored delta kernel at fixed time.
            up_px = cases["spot_up"]["scenario_market_anchored_mark"]
            dn_px = cases["spot_down"]["scenario_market_anchored_mark"]
            ivu_px = cases["iv_up"]["scenario_market_anchored_mark"]
            ivd_px = cases["iv_down"]["scenario_market_anchored_mark"]

            if right == "call":
                if up_px + MONO_TOL < dn_px:
                    blockers.append(f"call_spot_monotonicity_failed:{cid}")
            else:
                if dn_px + MONO_TOL < up_px:
                    blockers.append(f"put_spot_monotonicity_failed:{cid}")

            if ivu_px + MONO_TOL < ivd_px:
                blockers.append(f"iv_monotonicity_failed:{cid}")

            result = {
                "family_id": family_id,
                "request_id": request_id,
                "contract_id": cid,
                "right": right,
                "strike": strike,
                "current_spot": spot,
                "current_dte": dte,
                "current_iv": iv,
                "current_market_mark": mark,
                "baseline": baseline.to_dict(),
                "baseline_anchor_error": anchor_error,
                "perturbation_cases": cases,
            }
            leg_results.append(result)
            family_leg_results.append(result)

        structure_results.append({
            "family_id": family_id,
            "request_id": request_id,
            "leg_count_expected": len(legs),
            "leg_count_repriced": len(family_leg_results),
            "all_legs_repriced": len(family_leg_results) == len(legs),
        })

    if missing_inputs:
        blockers.append(
            f"repricing_inputs_missing_for_canary_legs:{len(missing_inputs)}"
        )
    if scenario_failures:
        blockers.append(
            f"scenario_repricing_failures:{len(scenario_failures)}"
        )

    if any(not x["all_legs_repriced"] for x in structure_results):
        blockers.append("not_all_canary_structure_legs_repriced")

    max_anchor_error = max(baseline_errors) if baseline_errors else None

    if blockers:
        is_ready = False
        decision = "MARK_TO_MARKET_REPRICING_KERNEL_CANARY_BLOCKED"
        next_gate = "RESOLVE_MARK_TO_MARKET_REPRICING_KERNEL_BLOCKERS"
    else:
        is_ready = True
        decision = "MARKET_ANCHORED_MARK_TO_MARKET_REPRICING_KERNEL_PROVEN"
        next_gate = "BUILD_FORECAST_CONDITIONED_SCENARIO_MODEL_CANARY"

    if RATE_CANARY == 0.0:
        warnings.append(
            "risk_free_rate_policy_not_locked; zero used only for deterministic canary"
        )
    if DIVIDEND_CANARY == 0.0:
        warnings.append(
            "dividend_yield_policy_not_locked; zero used only for deterministic canary"
        )
    warnings.append(
        "BSM_is_change_kernel_not_asserted_market_truth_for_American_equity_ETF_options"
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    rows_path = out_dir / "market_anchored_repricing_canary_leg_rows_v1137.jsonl"
    with rows_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in leg_results:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    structure_path = out_dir / "market_anchored_repricing_canary_structure_rows_v1137.jsonl"
    with structure_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in structure_results:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    contract = {
        "artifact_type": "signalforge_market_anchored_mark_to_market_repricing_contract",
        "runtime_version": VERSION,
        "engine_id": rp.ENGINE_ID,
        "engine_version": rp.ENGINE_VERSION,
        "decision_date": DAY,
        "method": {
            "baseline_market_anchor": "current observed mid",
            "change_kernel": "Black-Scholes-Merton European theoretical value",
            "scenario_mark_formula": (
                "max(0, scenario_intrinsic, "
                "scenario_BSM + (current_market_mid - current_BSM))"
            ),
            "after_expiration_behavior": (
                "return settlement_required; never fabricate a post-expiration mark"
            ),
        },
        "scope": {
            "production_scenario_distribution_built": False,
            "risk_free_rate_policy_locked": False,
            "dividend_yield_policy_locked": False,
            "American_early_exercise_model_locked": False,
            "surface_dynamics_model_locked": False,
            "execution_adjustment_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "next_runtime_consumer": (
            "forecast-conditioned scenario valuation inside Construction/Search"
        ),
    }
    contract_path = out_dir / "market_anchored_repricing_contract_v1137.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_market_anchored_mark_to_market_repricing_canary",
        "runtime_version": VERSION,
        "engine_id": rp.ENGINE_ID,
        "engine_version": rp.ENGINE_VERSION,
        "decision_date": DAY,
        "validated_structure_count": len(canary_rows),
        "repriced_leg_count": len(leg_results),
        "all_structure_results": structure_results,
        "synthetic_kernel_tests": synthetic,
        "baseline_anchor_error_max": max_anchor_error,
        "missing_input_count": len(missing_inputs),
        "scenario_failure_count": len(scenario_failures),
        "settlement_required_test_count": settlement_required_count,
        "is_ready": is_ready,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "current_market_mark_is_anchor": True,
            "BSM_used_as_change_kernel": True,
            "BSM_asserted_as_market_truth": False,
            "post_expiration_mark_fabrication_allowed": False,
            "production_scenario_model_built": False,
            "candidate_ranking_run": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "next_gate": next_gate,
        "contract": str(contract_path),
        "leg_rows": str(rows_path),
        "structure_rows": str(structure_path),
    }

    summary_path = out_dir / "market_anchored_repricing_canary_summary_v1137.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    failures_path = out_dir / "market_anchored_repricing_canary_failures_v1137.json"
    failures_path.write_text(
        json.dumps({
            "missing_inputs": missing_inputs,
            "scenario_failures": scenario_failures,
        }, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- repricing compact ---")
    print(f"structures:                   {len(canary_rows)}")
    print(f"repriced legs:                {len(leg_results)}")
    print(f"max baseline anchor error:    {max_anchor_error}")
    print(f"missing inputs:               {len(missing_inputs)}")
    print(f"scenario failures:            {len(scenario_failures)}")
    print(f"synthetic kernel passed:      {synthetic['passed']}")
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
    print(f"leg rows:                      {rows_path}")
    print(f"structure rows:                {structure_path}")
    print(f"summary:                       {summary_path}")
    print(f"failures:                      {failures_path}")

    if blockers:
        raise RuntimeError(
            "Market-anchored repricing canary blocked: "
            + ",".join(blockers)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
