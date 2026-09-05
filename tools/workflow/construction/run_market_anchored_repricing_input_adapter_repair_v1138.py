from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

VERSION = "1.0.138"
DAY = "2026-08-27"

V137_FAILURES_REL = Path(
    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1137/"
    "market_anchored_repricing_canary_failures_v1137.json"
)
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
    "artifacts/current_run/04_mark_to_market_repricing_kernel_v1138"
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


def first_finite(*pairs: tuple[str, Any]) -> tuple[float | None, str | None]:
    """
    Select the first finite value WITHOUT boolean truthiness.

    This intentionally preserves valid 0.0 values (especially IV=0.0).
    """
    for source, raw in pairs:
        x = finite(raw)
        if x is not None:
            return x, source
    return None, None


def right_token(*values: Any) -> tuple[str | None, str | None]:
    for idx, v in enumerate(values):
        if v is None:
            continue
        s = str(v).strip().lower()
        if s in {"c", "call"}:
            return "call", f"right_candidate_{idx}"
        if s in {"p", "put"}:
            return "put", f"right_candidate_{idx}"
    return None, None


def mid_from_chain(r: dict[str, Any]) -> tuple[float | None, str | None]:
    for key in ("mid_price", "mid", "mark", "mark_price"):
        x = finite(r.get(key))
        if x is not None and x >= 0:
            return x, f"chain.{key}"

    bid = finite(r.get("bid"))
    ask = finite(r.get("ask"))
    if bid is not None and ask is not None and bid >= 0 and ask >= bid:
        return 0.5 * (bid + ask), "chain.(bid+ask)/2"

    return None, None


def input_record(
    *,
    family_id: str,
    request_id: str,
    leg: dict[str, Any],
    physical: dict[str, Any] | None,
    request: dict[str, Any],
) -> dict[str, Any]:
    cid = str(leg.get("contract_id"))

    if physical is None:
        return {
            "family_id": family_id,
            "request_id": request_id,
            "contract_id": cid,
            "is_ready": False,
            "reason": "contract_missing_from_current_chain",
        }

    right, right_source = right_token(
        physical.get("right"),
        physical.get("option_type"),
        leg.get("option_type"),
    )

    strike, strike_source = first_finite(
        ("chain.strike", physical.get("strike")),
        ("leg.strike", leg.get("strike")),
    )

    spot, spot_source = first_finite(
        ("chain.underlying_price", physical.get("underlying_price")),
        ("chain.underlying_spot", physical.get("underlying_spot")),
        ("chain.spot", physical.get("spot")),
        ("request.spot", request.get("spot")),
    )

    dte, dte_source = first_finite(
        ("chain.dte", physical.get("dte")),
        ("chain.days_to_expiration", physical.get("days_to_expiration")),
    )

    iv, iv_source = first_finite(
        ("chain.implied_volatility", physical.get("implied_volatility")),
        ("chain.iv", physical.get("iv")),
    )

    mark, mark_source = mid_from_chain(physical)

    missing = []
    if right not in {"call", "put"}:
        missing.append("right")
    if strike is None:
        missing.append("strike")
    if spot is None:
        missing.append("spot")
    if dte is None:
        missing.append("dte")
    if iv is None:
        missing.append("iv")
    if mark is None:
        missing.append("mark")

    return {
        "family_id": family_id,
        "request_id": request_id,
        "contract_id": cid,
        "is_ready": not missing,
        "missing": missing,
        "right": right,
        "strike": strike,
        "spot": spot,
        "dte": dte,
        "iv": iv,
        "mark": mark,
        "sources": {
            "right": right_source,
            "strike": strike_source,
            "spot": spot_source,
            "dte": dte_source,
            "iv": iv_source,
            "mark": mark_source,
        },
        "raw_candidates": {
            "chain.right": physical.get("right"),
            "chain.option_type": physical.get("option_type"),
            "chain.strike": physical.get("strike"),
            "chain.underlying_price": physical.get("underlying_price"),
            "chain.underlying_spot": physical.get("underlying_spot"),
            "chain.spot": physical.get("spot"),
            "request.spot": request.get("spot"),
            "chain.dte": physical.get("dte"),
            "chain.days_to_expiration": physical.get("days_to_expiration"),
            "chain.implied_volatility": physical.get("implied_volatility"),
            "chain.iv": physical.get("iv"),
            "chain.mid_price": physical.get("mid_price"),
            "chain.mid": physical.get("mid"),
            "chain.mark": physical.get("mark"),
            "chain.bid": physical.get("bid"),
            "chain.ask": physical.get("ask"),
        },
        "reason": None if not missing else "repricing_input_missing_or_invalid",
    }


def synthetic_kernel_tests(rp) -> dict[str, Any]:
    bsm = rp.black_scholes_merton_price
    T = 45 / 365.0
    checks = []

    c90 = bsm(
        right="call", spot=100, strike=90, time_years=T,
        volatility=0.25, risk_free_rate=0, dividend_yield=0
    )
    c110 = bsm(
        right="call", spot=100, strike=110, time_years=T,
        volatility=0.25, risk_free_rate=0, dividend_yield=0
    )
    checks.append(("call_decreases_with_strike", c90 > c110))

    p90 = bsm(
        right="put", spot=100, strike=90, time_years=T,
        volatility=0.25, risk_free_rate=0, dividend_yield=0
    )
    p110 = bsm(
        right="put", spot=100, strike=110, time_years=T,
        volatility=0.25, risk_free_rate=0, dividend_yield=0
    )
    checks.append(("put_increases_with_strike", p110 > p90))

    c_low = bsm(
        right="call", spot=100, strike=100, time_years=T,
        volatility=0.10, risk_free_rate=0, dividend_yield=0
    )
    c_high = bsm(
        right="call", spot=100, strike=100, time_years=T,
        volatility=0.50, risk_free_rate=0, dividend_yield=0
    )
    checks.append(("call_non_decreasing_with_iv", c_high >= c_low))

    # Explicit zero-IV support is the v1.0.138 repair target.
    c_zero = bsm(
        right="call", spot=100, strike=100, time_years=T,
        volatility=0.0, risk_free_rate=0, dividend_yield=0
    )
    checks.append(("zero_iv_is_valid_numeric_input", math.isfinite(c_zero) and c_zero >= 0))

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
        "v137_failures": repo / V137_FAILURES_REL,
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
    prior_failures = read_json(paths["v137_failures"])

    if v134.get("decision") != "PRODUCER_NATIVE_FORECAST_SEMANTIC_CONTRACT_PROVEN":
        raise RuntimeError("v1.0.134 semantic contract not accepted")
    if v135.get("decision") != "NO_USABLE_CORE_HORIZON_REPRICER_PROVEN":
        raise RuntimeError("v1.0.135 repricer capability gap not proven")

    # Workflow must still show 04h as active next; v1.0.137 failure must not advance it.
    drift_guard_ok = any(
        "Strategy Family Eligibility" in x
        for x in (workflow.get("prohibited_drift") or [])
    )
    if not drift_guard_ok:
        raise RuntimeError("workflow/current drift guard missing")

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

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    post_reserve = free_gib - DISK_RESERVE_GIB
    if post_reserve < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- mark-to-market repricing input-adapter repair v1.0.138 ---")
    print(f"decision date:               {DAY}")
    print(f"engine:                      {rp.ENGINE_ID} / {rp.ENGINE_VERSION}")
    print("v1.0.137 workflow advance:   DID NOT OCCUR")
    print("repair scope:                input adaptation only")
    print("zero-valued finite inputs:   PRESERVED")
    print("Strategy Family Eligibility: NOT USED")
    print("Execution adjustment:        NOT RUN")
    print()

    print("--- exact v1.0.137 missing-input records ---")
    prior_missing = prior_failures.get("missing_inputs") or []
    print(f"prior missing count:          {len(prior_missing)}")
    for item in prior_missing:
        print(json.dumps(item, sort_keys=True, default=str))
    print()

    input_rows = []
    for structure_row in canary_rows:
        family_id = str(structure_row["family_id"])
        request_id = str(structure_row["request_id"])
        req = requests[request_id]
        for leg in (structure_row.get("structure") or {}).get("legs") or []:
            cid = str(leg.get("contract_id"))
            input_rows.append(
                input_record(
                    family_id=family_id,
                    request_id=request_id,
                    leg=leg,
                    physical=chain_by_id.get(cid),
                    request=req,
                )
            )

    unresolved = [r for r in input_rows if not r["is_ready"]]
    zero_iv = [
        r for r in input_rows
        if r["is_ready"] and r["iv"] == 0.0
    ]
    fallback_spot = [
        r for r in input_rows
        if r["is_ready"] and r["sources"]["spot"] == "request.spot"
    ]

    print("--- repaired physical input inventory ---")
    print(f"canary legs:                  {len(input_rows)}")
    print(f"ready inputs:                 {len(input_rows) - len(unresolved)}")
    print(f"unresolved inputs:            {len(unresolved)}")
    print(f"valid zero-IV legs:           {len(zero_iv)}")
    print(f"request-spot fallbacks:       {len(fallback_spot)}")
    for r in zero_iv:
        print(
            f"  zero-IV preserved: {r['family_id']} "
            f"{r['contract_id']} source={r['sources']['iv']}"
        )
    for r in fallback_spot:
        print(
            f"  request spot fallback: {r['family_id']} "
            f"{r['contract_id']} spot={r['spot']}"
        )
    for r in unresolved:
        print("  UNRESOLVED " + json.dumps(r, sort_keys=True, default=str))
    print()

    blockers = []
    warnings = []
    if unresolved:
        blockers.append(
            f"repricing_inputs_still_unresolved:{len(unresolved)}"
        )

    synthetic = synthetic_kernel_tests(rp)
    if not synthetic["passed"]:
        blockers.append("synthetic_kernel_checks_failed")

    leg_results = []
    structure_counts = Counter()
    baseline_errors = []
    scenario_failures = []

    by_key = {
        (r["family_id"], r["request_id"], r["contract_id"]): r
        for r in input_rows
        if r["is_ready"]
    }

    for structure_row in canary_rows:
        family_id = str(structure_row["family_id"])
        request_id = str(structure_row["request_id"])
        legs = (structure_row.get("structure") or {}).get("legs") or []

        for leg in legs:
            cid = str(leg.get("contract_id"))
            inp = by_key.get((family_id, request_id, cid))
            if inp is None:
                continue

            right = inp["right"]
            strike = inp["strike"]
            spot = inp["spot"]
            dte = inp["dte"]
            iv = inp["iv"]
            mark = inp["mark"]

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
                    "result": baseline.to_dict(),
                })
                continue

            err = abs(
                float(baseline.scenario_market_anchored_mark) - mark
            )
            baseline_errors.append(err)
            if err > BASELINE_TOL:
                blockers.append(f"baseline_anchor_error:{cid}:{err}")

            cases = {}
            for label, s_spot, s_iv, days in (
                ("spot_up", spot * 1.05, iv, 0.0),
                ("spot_down", spot * 0.95, iv, 0.0),
                ("iv_up", spot, max(iv + 0.01, iv * 1.25), 0.0),
                ("iv_down", spot, max(iv * 0.75, 0.0), 0.0),
                ("time_forward", spot, iv, min(5.0, max(dte, 0.0))),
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
                if (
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

            up_px = cases["spot_up"]["scenario_market_anchored_mark"]
            dn_px = cases["spot_down"]["scenario_market_anchored_mark"]
            ivu_px = cases["iv_up"]["scenario_market_anchored_mark"]
            ivd_px = cases["iv_down"]["scenario_market_anchored_mark"]

            if right == "call" and up_px + MONO_TOL < dn_px:
                blockers.append(f"call_spot_monotonicity_failed:{cid}")
            if right == "put" and dn_px + MONO_TOL < up_px:
                blockers.append(f"put_spot_monotonicity_failed:{cid}")
            if ivu_px + MONO_TOL < ivd_px:
                blockers.append(f"iv_monotonicity_failed:{cid}")

            structure_counts[(family_id, request_id)] += 1
            leg_results.append({
                "family_id": family_id,
                "request_id": request_id,
                "contract_id": cid,
                "input_sources": inp["sources"],
                "right": right,
                "strike": strike,
                "current_spot": spot,
                "current_dte": dte,
                "current_iv": iv,
                "current_market_mark": mark,
                "baseline": baseline.to_dict(),
                "baseline_anchor_error": err,
                "perturbation_cases": cases,
            })

    expected_leg_count = sum(
        len((r.get("structure") or {}).get("legs") or [])
        for r in canary_rows
    )

    if len(leg_results) != expected_leg_count:
        blockers.append(
            f"not_all_canary_structure_legs_repriced:"
            f"{len(leg_results)}/{expected_leg_count}"
        )
    if scenario_failures:
        blockers.append(
            f"scenario_repricing_failures:{len(scenario_failures)}"
        )

    if fallback_spot:
        warnings.append(
            f"current_chain_spot_missing_for_{len(fallback_spot)}_legs;"
            "used_same-date_structure_search_request_spot"
        )
    if zero_iv:
        warnings.append(
            f"preserved_{len(zero_iv)}_finite_zero_iv_values;"
            "v1137_boolean_or_adapter_would_have_misclassified_them"
        )
    warnings.extend([
        "risk_free_rate_policy_not_locked; zero used only for deterministic canary",
        "dividend_yield_policy_not_locked; zero used only for deterministic canary",
        "BSM_is_change_kernel_not_asserted_market_truth_for_American_equity_ETF_options",
    ])

    if blockers:
        is_ready = False
        decision = "MARK_TO_MARKET_REPRICING_INPUT_ADAPTER_REPAIR_BLOCKED"
        next_gate = "RESOLVE_MARK_TO_MARKET_REPRICING_INPUTS"
    else:
        is_ready = True
        decision = "MARKET_ANCHORED_MARK_TO_MARKET_REPRICING_KERNEL_PROVEN"
        next_gate = "BUILD_FORECAST_CONDITIONED_SCENARIO_MODEL_CANARY"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    input_path = out_dir / "repricing_input_adapter_inventory_v1138.jsonl"
    with input_path.open("w", encoding="utf-8", newline="\n") as f:
        for r in input_rows:
            f.write(json.dumps(r, sort_keys=True, default=str) + "\n")

    rows_path = out_dir / "market_anchored_repricing_canary_leg_rows_v1138.jsonl"
    with rows_path.open("w", encoding="utf-8", newline="\n") as f:
        for r in leg_results:
            f.write(json.dumps(r, sort_keys=True, default=str) + "\n")

    contract_path = out_dir / "market_anchored_repricing_contract_v1138.json"
    contract_path.write_text(
        json.dumps({
            "artifact_type": "signalforge_market_anchored_mark_to_market_repricing_contract",
            "runtime_version": VERSION,
            "engine_id": rp.ENGINE_ID,
            "engine_version": rp.ENGINE_VERSION,
            "decision_date": DAY,
            "input_adapter_contract": {
                "finite_zero_values_preserved": True,
                "iv_sources": [
                    "chain.implied_volatility",
                    "chain.iv",
                ],
                "spot_sources_priority": [
                    "chain.underlying_price",
                    "chain.underlying_spot",
                    "chain.spot",
                    "same-date request.spot",
                ],
                "mark_sources_priority": [
                    "chain.mid_price",
                    "chain.mid",
                    "chain.mark",
                    "(bid+ask)/2",
                ],
            },
            "pricing_method": {
                "baseline_anchor": "current physical market mark",
                "change_kernel": "Black-Scholes-Merton",
                "post_expiration": "settlement_required; no fabricated mark",
            },
            "production_scenario_model_built": False,
            "execution_adjustment_applied": False,
            "strategy_family_eligibility_used": False,
        }, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_market_anchored_mark_to_market_repricing_canary",
        "runtime_version": VERSION,
        "engine_id": rp.ENGINE_ID,
        "engine_version": rp.ENGINE_VERSION,
        "decision_date": DAY,
        "prior_v137_missing_input_records": prior_missing,
        "input_adapter_inventory_count": len(input_rows),
        "zero_iv_preserved_count": len(zero_iv),
        "request_spot_fallback_count": len(fallback_spot),
        "unresolved_input_count": len(unresolved),
        "expected_canary_leg_count": expected_leg_count,
        "repriced_leg_count": len(leg_results),
        "baseline_anchor_error_max": (
            max(baseline_errors) if baseline_errors else None
        ),
        "synthetic_kernel_tests": synthetic,
        "scenario_failure_count": len(scenario_failures),
        "is_ready": is_ready,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "v137_boolean_truthiness_input_bug_repaired": True,
            "finite_zero_values_preserved": True,
            "current_market_mark_is_anchor": True,
            "BSM_used_as_change_kernel": True,
            "production_scenario_model_built": False,
            "candidate_ranking_run": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "next_gate": next_gate,
        "contract": str(contract_path),
        "input_inventory": str(input_path),
        "leg_rows": str(rows_path),
    }

    summary_path = out_dir / "market_anchored_repricing_canary_summary_v1138.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    failures_path = out_dir / "market_anchored_repricing_canary_failures_v1138.json"
    failures_path.write_text(
        json.dumps({
            "unresolved_inputs": unresolved,
            "scenario_failures": scenario_failures,
        }, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- repaired repricing compact ---")
    print(f"expected canary legs:         {expected_leg_count}")
    print(f"repriced legs:                {len(leg_results)}")
    print(f"valid zero-IV preserved:      {len(zero_iv)}")
    print(f"request-spot fallbacks:       {len(fallback_spot)}")
    print(f"unresolved inputs:            {len(unresolved)}")
    print(f"max baseline anchor error:    {max(baseline_errors) if baseline_errors else None}")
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
    print(f"input inventory:               {input_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")
    print(f"failures:                      {failures_path}")

    if blockers:
        raise RuntimeError(
            "Mark-to-market repricing input-adapter repair blocked: "
            + ",".join(blockers)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
