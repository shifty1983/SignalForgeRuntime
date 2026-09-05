from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

VERSION = "1.0.135"
DAY = "2026-08-27"

V134_SUMMARY_REL = Path(
    "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/"
    "producer_native_forecast_semantic_summary_v1134.json"
)
V133_INVENTORY_REL = Path(
    "artifacts/current_run/04_forecast_semantics_repricing_reconciliation_v1133/"
    "callable_pricing_api_inventory_v1133.json"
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

OUT_DIR_REL = Path(
    "artifacts/current_run/04_horizon_repricing_api_canary_v1135"
)

MAX_CANDIDATES_TO_TRY = 25

PARAM_ALIASES = {
    "spot": {
        "spot", "s", "underlying", "underlying_price", "stock_price",
        "underlying_spot", "spot_price",
    },
    "strike": {"strike", "k"},
    "time_years": {
        "time_to_expiry", "time_to_maturity", "t", "tte",
        "years_to_expiry", "years_to_maturity",
    },
    "time_days": {
        "dte", "days_to_expiration", "days_to_expiry",
        "days_to_maturity", "remaining_dte",
    },
    "vol": {
        "vol", "volatility", "iv", "implied_volatility", "sigma",
    },
    "rate": {
        "rate", "r", "risk_free_rate", "riskfree_rate",
        "risk_free", "rf_rate",
    },
    "dividend": {
        "q", "dividend_yield", "dividend_rate", "yield_rate",
    },
    "right": {
        "option_type", "right", "call_put", "cp", "put_call",
    },
    "is_call": {"is_call"},
}

PRICE_KEYS = (
    "price", "option_price", "theoretical_price", "theoretical_value",
    "value", "mark", "fair_value",
)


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


def parse_date(v: Any) -> date | None:
    if v is None:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def normalize_name(name: str) -> str:
    return name.strip().lower()


def canonical_param(name: str) -> str | None:
    n = normalize_name(name)
    for canonical, aliases in PARAM_ALIASES.items():
        if n in aliases:
            return canonical
    return None


def module_name_from_path(repo: Path, path: Path) -> str | None:
    src = repo / "src"
    try:
        rel = path.resolve().relative_to(src.resolve())
    except ValueError:
        return None
    if rel.suffix.lower() != ".py":
        return None
    parts = list(rel.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def containing_class(path: Path, line_no: int, function_name: str) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
        tree = ast.parse(text, filename=str(path))
    except (OSError, SyntaxError):
        return None

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for child in ast.walk(node):
                if (
                    isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and child.name == function_name
                    and getattr(child, "lineno", None) == line_no
                ):
                    return node.name
    return None


def resolve_callable(repo: Path, item: dict[str, Any]) -> tuple[Any | None, str | None]:
    path = Path(item["path"])
    module_name = module_name_from_path(repo, path)
    if module_name is None:
        return None, "not_importable_from_src"

    try:
        module = importlib.import_module(module_name)
    except Exception as exc:
        return None, f"module_import_failed:{type(exc).__name__}:{exc}"

    if item.get("kind") != "function":
        return None, "inventory_item_is_not_function"

    name = str(item["name"])
    class_name = containing_class(path, int(item["line_number"]), name)

    if class_name is None:
        fn = getattr(module, name, None)
        if not callable(fn):
            return None, "module_function_not_found"
        return fn, None

    cls = getattr(module, class_name, None)
    if cls is None:
        return None, f"containing_class_not_found:{class_name}"

    try:
        sig = inspect.signature(cls)
        required_ctor = [
            p for p in sig.parameters.values()
            if p.default is inspect._empty
            and p.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            )
        ]
        if required_ctor:
            return None, (
                "class_requires_constructor_arguments:"
                + ",".join(p.name for p in required_ctor)
            )
        obj = cls()
    except Exception as exc:
        return None, f"class_instantiation_failed:{type(exc).__name__}:{exc}"

    fn = getattr(obj, name, None)
    if not callable(fn):
        return None, "bound_method_not_found"
    return fn, None


def signature_plan(fn: Any) -> dict[str, Any]:
    try:
        sig = inspect.signature(fn)
    except Exception as exc:
        return {
            "is_mappable": False,
            "reason": f"signature_failed:{type(exc).__name__}:{exc}",
        }

    params = []
    unmapped_required = []
    mapping = {}

    for p in sig.parameters.values():
        if p.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            params.append({
                "name": p.name,
                "kind": str(p.kind),
                "required": False,
                "canonical": None,
            })
            continue

        required = p.default is inspect._empty
        canonical = canonical_param(p.name)
        mapping[p.name] = canonical
        params.append({
            "name": p.name,
            "kind": str(p.kind),
            "required": required,
            "canonical": canonical,
            "default": (
                None if p.default is inspect._empty else repr(p.default)
            ),
        })
        if required and canonical is None:
            unmapped_required.append(p.name)

    mapped = {c for c in mapping.values() if c}

    # A true general option repricer needs at least spot, strike, time, vol.
    has_core = (
        "spot" in mapped
        and "strike" in mapped
        and ("time_years" in mapped or "time_days" in mapped)
        and "vol" in mapped
    )

    return {
        "is_mappable": not unmapped_required and has_core,
        "has_core_pricing_inputs": has_core,
        "unmapped_required_parameters": unmapped_required,
        "parameter_mapping": mapping,
        "parameters": params,
        "signature": str(sig),
    }


def build_kwargs(
    plan: dict[str, Any],
    *,
    spot: float,
    strike: float,
    days: float,
    vol: float,
    rate: float,
    dividend: float,
    right: str,
    right_style: str = "word",
) -> dict[str, Any]:
    kwargs = {}

    if right_style == "word":
        right_value = right
    elif right_style == "letter":
        right_value = "C" if right == "call" else "P"
    elif right_style == "upper_word":
        right_value = right.upper()
    else:
        right_value = right

    for name, canonical in plan["parameter_mapping"].items():
        if canonical is None:
            continue
        if canonical == "spot":
            kwargs[name] = spot
        elif canonical == "strike":
            kwargs[name] = strike
        elif canonical == "time_years":
            kwargs[name] = max(days, 0.0) / 365.0
        elif canonical == "time_days":
            kwargs[name] = max(days, 0.0)
        elif canonical == "vol":
            kwargs[name] = vol
        elif canonical == "rate":
            kwargs[name] = rate
        elif canonical == "dividend":
            kwargs[name] = dividend
        elif canonical == "right":
            kwargs[name] = right_value
        elif canonical == "is_call":
            kwargs[name] = right == "call"
    return kwargs


def extract_price(value: Any) -> float | None:
    x = finite(value)
    if x is not None:
        return x

    if isinstance(value, dict):
        for key in PRICE_KEYS:
            if key in value:
                x = finite(value[key])
                if x is not None:
                    return x

    if isinstance(value, (tuple, list)) and value:
        for v in value:
            x = finite(v)
            if x is not None:
                return x

    for key in PRICE_KEYS:
        if hasattr(value, key):
            x = finite(getattr(value, key))
            if x is not None:
                return x

    return None


def call_price(
    fn: Any,
    plan: dict[str, Any],
    *,
    spot: float,
    strike: float,
    days: float,
    vol: float,
    rate: float,
    dividend: float,
    right: str,
) -> tuple[float | None, dict[str, Any]]:
    errors = []

    # If the API has no right selector, it might be call-only or put-only.
    has_right = (
        "right" in plan["parameter_mapping"].values()
        or "is_call" in plan["parameter_mapping"].values()
    )

    styles = ["word", "letter", "upper_word"] if has_right else ["word"]

    for style in styles:
        kwargs = build_kwargs(
            plan,
            spot=spot,
            strike=strike,
            days=days,
            vol=vol,
            rate=rate,
            dividend=dividend,
            right=right,
            right_style=style,
        )
        try:
            result = fn(**kwargs)
        except Exception as exc:
            errors.append(
                f"{style}:{type(exc).__name__}:{exc}"
            )
            continue

        price = extract_price(result)
        if price is None:
            errors.append(
                f"{style}:return_not_price_like:{type(result).__name__}"
            )
            continue

        return price, {
            "right_style": style,
            "kwargs": kwargs,
            "raw_return_repr": repr(result)[:1000],
        }

    return None, {"errors": errors}


def synthetic_tests(fn: Any, plan: dict[str, Any]) -> dict[str, Any]:
    cases = {}
    failures = []

    params = dict(rate=0.04, dividend=0.0, days=180.0)

    requests = {
        "call_atm": dict(spot=100, strike=100, vol=0.20, right="call"),
        "call_itm": dict(spot=100, strike=90, vol=0.20, right="call"),
        "call_otm": dict(spot=100, strike=110, vol=0.20, right="call"),
        "put_atm": dict(spot=100, strike=100, vol=0.20, right="put"),
        "put_otm": dict(spot=100, strike=90, vol=0.20, right="put"),
        "put_itm": dict(spot=100, strike=110, vol=0.20, right="put"),
        "call_low_vol": dict(spot=100, strike=100, vol=0.10, right="call"),
        "call_high_vol": dict(spot=100, strike=100, vol=0.40, right="call"),
        "put_low_vol": dict(spot=100, strike=100, vol=0.10, right="put"),
        "put_high_vol": dict(spot=100, strike=100, vol=0.40, right="put"),
    }

    for label, spec in requests.items():
        price, meta = call_price(
            fn, plan,
            rate=params["rate"],
            dividend=params["dividend"],
            days=params["days"],
            **spec,
        )
        cases[label] = {"price": price, "call_meta": meta}
        if price is None:
            failures.append(f"{label}:no_numeric_price")
        elif price < 0 or price > 500:
            failures.append(f"{label}:implausible_price:{price}")

    def p(label: str) -> float | None:
        return cases[label]["price"]

    if p("call_itm") is not None and p("call_otm") is not None:
        if not p("call_itm") > p("call_otm"):
            failures.append("call_price_not_decreasing_with_strike")

    if p("put_itm") is not None and p("put_otm") is not None:
        if not p("put_itm") > p("put_otm"):
            failures.append("put_price_not_increasing_with_strike")

    if p("call_high_vol") is not None and p("call_low_vol") is not None:
        if p("call_high_vol") + 1e-12 < p("call_low_vol"):
            failures.append("call_price_decreases_with_volatility")

    if p("put_high_vol") is not None and p("put_low_vol") is not None:
        if p("put_high_vol") + 1e-12 < p("put_low_vol"):
            failures.append("put_price_decreases_with_volatility")

    return {
        "passed": not failures,
        "failures": failures,
        "cases": cases,
    }


def validate_candidates(
    repo: Path, inventory: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    candidates = inventory.get("callables") or []
    attempts = []

    # Prefer non-historical, higher-scored items.
    ordered = sorted(
        candidates,
        key=lambda x: (
            bool(x.get("historical_only_hint")),
            -int(x.get("repricer_evidence_score") or 0),
            str(x.get("relative") or ""),
            int(x.get("line_number") or 0),
        ),
    )

    for item in ordered[:MAX_CANDIDATES_TO_TRY]:
        attempt = {
            "candidate": item,
            "resolved": False,
            "callable_error": None,
            "signature_plan": None,
            "synthetic_tests": None,
            "usable": False,
        }

        if item.get("historical_only_hint"):
            attempt["callable_error"] = "historical_only_hint"
            attempts.append(attempt)
            continue

        fn, err = resolve_callable(repo, item)
        if err is not None or fn is None:
            attempt["callable_error"] = err
            attempts.append(attempt)
            continue

        attempt["resolved"] = True
        plan = signature_plan(fn)
        attempt["signature_plan"] = plan

        if not plan.get("is_mappable"):
            attempts.append(attempt)
            continue

        tests = synthetic_tests(fn, plan)
        attempt["synthetic_tests"] = tests
        attempt["usable"] = bool(tests["passed"])
        attempts.append(attempt)

        if attempt["usable"]:
            return attempts, attempt

    return attempts, None


def canary_repricing_coverage(
    *,
    selected_attempt: dict[str, Any] | None,
    repo: Path,
    canary_rows: list[dict[str, Any]],
    requests: dict[str, dict[str, Any]],
    chain_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    relation_counts = Counter()
    repricable_leg_count = 0
    expired_before_horizon_leg_count = 0
    total_leg_count = 0
    api_success_count = 0
    api_failure_count = 0
    examples = []

    fn = None
    plan = None
    if selected_attempt is not None:
        fn, err = resolve_callable(repo, selected_attempt["candidate"])
        if err is None:
            plan = selected_attempt["signature_plan"]

    for row in canary_rows:
        request_id = str(row["request_id"])
        req = requests[request_id]
        horizon = int(req["horizon_days"])
        decision = parse_date(req["decision_date"])
        horizon_date = decision.fromordinal(decision.toordinal() + horizon)

        expected_return = finite((req.get("forecast") or {}).get("expected_return"))
        structure = row.get("structure") or {}
        legs = structure.get("legs") or []

        family_exp = []
        family_result = {
            "family_id": row.get("family_id"),
            "request_id": request_id,
            "horizon_days": horizon,
            "legs": [],
        }

        for leg in legs:
            total_leg_count += 1
            cid = str(leg.get("contract_id"))
            physical = chain_by_id.get(cid)
            if physical is None:
                family_result["legs"].append({
                    "contract_id": cid,
                    "status": "missing_chain_contract",
                })
                api_failure_count += 1
                continue

            exp = parse_date(physical.get("expiration"))
            family_exp.append(exp)
            remaining_days = (exp - horizon_date).days
            right = str(physical.get("right") or "").lower()
            strike = finite(physical.get("strike"))
            current_spot = finite(physical.get("underlying_price"))
            current_iv = finite(physical.get("implied_volatility"))

            if remaining_days < 0:
                expired_before_horizon_leg_count += 1
                family_result["legs"].append({
                    "contract_id": cid,
                    "expiration": exp.isoformat(),
                    "remaining_days_at_horizon": remaining_days,
                    "status": "expired_before_forecast_horizon_requires_path_settlement",
                })
                continue

            repricable_leg_count += 1

            call_result = None
            if (
                fn is not None
                and plan is not None
                and strike is not None
                and current_spot is not None
                and current_iv is not None
                and expected_return is not None
            ):
                # API plumbing test only. expected_return is used solely to form
                # one deterministic test spot. This is NOT the production scenario model.
                scenario_spot = current_spot * (1.0 + expected_return)
                price, meta = call_price(
                    fn, plan,
                    spot=scenario_spot,
                    strike=strike,
                    days=max(remaining_days, 0),
                    vol=max(current_iv, 1e-6),
                    rate=0.04,
                    dividend=0.0,
                    right=right,
                )
                if price is None:
                    api_failure_count += 1
                    call_result = {
                        "status": "api_call_failed",
                        "meta": meta,
                    }
                else:
                    api_success_count += 1
                    call_result = {
                        "status": "api_call_succeeded",
                        "scenario_spot_for_plumbing_only": scenario_spot,
                        "scenario_iv_for_plumbing_only": current_iv,
                        "price": price,
                        "meta": meta,
                    }

            family_result["legs"].append({
                "contract_id": cid,
                "expiration": exp.isoformat(),
                "remaining_days_at_horizon": remaining_days,
                "status": "alive_at_forecast_horizon",
                "api_test": call_result,
            })

        unique_exp = sorted({x for x in family_exp if x is not None})
        if len(unique_exp) == 1:
            if unique_exp[0] > horizon_date:
                relation = "single_expiry_after_horizon"
            elif unique_exp[0] == horizon_date:
                relation = "single_expiry_at_horizon"
            else:
                relation = "single_expiry_before_horizon"
        elif len(unique_exp) >= 2:
            if horizon_date < unique_exp[0]:
                relation = "cross_expiry_horizon_before_both"
            elif unique_exp[0] < horizon_date < unique_exp[-1]:
                relation = "cross_expiry_horizon_between_expiries"
            elif horizon_date == unique_exp[0]:
                relation = "cross_expiry_horizon_at_near_expiry"
            elif horizon_date == unique_exp[-1]:
                relation = "cross_expiry_horizon_at_far_expiry"
            else:
                relation = "cross_expiry_other"
        else:
            relation = "missing_expiry"

        relation_counts[relation] += 1
        family_result["horizon_expiry_relation"] = relation

        if len(examples) < 30:
            examples.append(family_result)

    return {
        "structure_relation_counts": dict(relation_counts),
        "total_leg_count": total_leg_count,
        "repricable_at_horizon_leg_count": repricable_leg_count,
        "expired_before_horizon_leg_count": expired_before_horizon_leg_count,
        "api_success_count": api_success_count,
        "api_failure_count": api_failure_count,
        "requires_path_settlement": expired_before_horizon_leg_count > 0,
        "examples": examples,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    src = repo / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))

    paths = {
        "v134": repo / V134_SUMMARY_REL,
        "inventory": repo / V133_INVENTORY_REL,
        "canary": repo / CANARY_ROWS_REL,
        "requests": repo / REQUEST_ROWS_REL,
        "chain": repo / CHAIN_ROWS_REL,
    }
    for label, p in paths.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v134 = read_json(paths["v134"])
    if v134.get("decision") != "PRODUCER_NATIVE_FORECAST_SEMANTIC_CONTRACT_PROVEN":
        raise RuntimeError("v1.0.134 semantic contract not accepted")

    inventory = read_json(paths["inventory"])
    canary_rows = read_jsonl(paths["canary"])
    request_rows = read_jsonl(paths["requests"])
    requests = {str(r["request_id"]): r for r in request_rows}
    chain = read_jsonl(paths["chain"])
    chain_by_id = {
        str(r["contract_id"]): r
        for r in chain
        if r.get("contract_id")
    }

    print("--- possible horizon repricer API canary v1.0.135 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"validated structures:        {len(canary_rows)}", flush=True)
    print(f"pricing callables inventoried:{len(inventory.get('callables') or [])}", flush=True)
    print("candidate ranking:           NOT RUN", flush=True)
    print("scenario distribution:       NOT BUILT", flush=True)
    print("Execution adjustment:        NOT RUN", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print()

    attempts, selected = validate_candidates(repo, inventory)

    print("--- callable API attempts ---", flush=True)
    for a in attempts:
        c = a["candidate"]
        plan = a.get("signature_plan") or {}
        tests = a.get("synthetic_tests") or {}
        print(
            f"score={int(c.get('repricer_evidence_score') or 0):>3} "
            f"resolved={str(a['resolved']):<5} "
            f"mappable={str(plan.get('is_mappable')):<5} "
            f"synthetic={str(tests.get('passed')):<5} "
            f"{c.get('relative')}::{c.get('signature')}",
            flush=True,
        )
        if a.get("callable_error"):
            print(f"  reason: {a['callable_error']}", flush=True)
        if plan.get("unmapped_required_parameters"):
            print(
                f"  unmapped required: "
                f"{plan['unmapped_required_parameters']}",
                flush=True,
            )
        if tests.get("failures"):
            print(f"  synthetic failures: {tests['failures']}", flush=True)

    print()
    if selected is None:
        print("--- selected usable repricer ---", flush=True)
        print("NONE", flush=True)
    else:
        c = selected["candidate"]
        print("--- selected usable repricer ---", flush=True)
        print(f"path:                         {c['relative']}", flush=True)
        print(f"signature:                    {c['signature']}", flush=True)
        print(f"score:                        {c['repricer_evidence_score']}", flush=True)
        print(f"mapping:                      {selected['signature_plan']['parameter_mapping']}", flush=True)

    coverage = canary_repricing_coverage(
        selected_attempt=selected,
        repo=repo,
        canary_rows=canary_rows,
        requests=requests,
        chain_by_id=chain_by_id,
    )

    print()
    print("--- canary horizon-valuation coverage ---", flush=True)
    print(f"structure relations:          {coverage['structure_relation_counts']}", flush=True)
    print(f"total legs:                   {coverage['total_leg_count']}", flush=True)
    print(f"alive at horizon:             {coverage['repricable_at_horizon_leg_count']}", flush=True)
    print(f"expired before horizon:       {coverage['expired_before_horizon_leg_count']}", flush=True)
    print(f"repricer API successes:       {coverage['api_success_count']}", flush=True)
    print(f"repricer API failures:        {coverage['api_failure_count']}", flush=True)
    print(f"path settlement required:     {coverage['requires_path_settlement']}", flush=True)

    warnings = []
    blockers = []

    if selected is None:
        decision = "NO_USABLE_CORE_HORIZON_REPRICER_PROVEN"
        next_gate = "BUILD_FORECAST_HORIZON_MARK_TO_MARKET_REPRICER_CANARY"
        warnings.append(
            "v1133_possible_repricer_candidate_not_validated_as_general_option_repricing_api"
        )
    else:
        decision = "CORE_HORIZON_REPRICER_API_VALIDATED"
        if coverage["api_failure_count"] > 0:
            blockers.append("validated_repricer_failed_on_alive_canary_legs")
            next_gate = "RESOLVE_REPRICER_CANARY_API_FAILURES"
        elif coverage["requires_path_settlement"]:
            warnings.append(
                "cross_expiry_candidates_require_near_leg_path_settlement_before_forecast_horizon"
            )
            next_gate = "DESIGN_MULTI_TIME_FORECAST_SCENARIO_VALUATION_CANARY"
        else:
            next_gate = "DESIGN_FORECAST_SCENARIO_VALUATION_CANARY"

    is_ready = not blockers

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    attempts_path = out_dir / "horizon_repricing_callable_attempts_v1135.json"
    attempts_path.write_text(
        json.dumps(attempts, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    coverage_path = out_dir / "canary_horizon_repricing_coverage_v1135.json"
    coverage_path.write_text(
        json.dumps(coverage, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    selected_contract = None
    if selected is not None:
        selected_contract = {
            "candidate": selected["candidate"],
            "signature_plan": selected["signature_plan"],
            "synthetic_tests": selected["synthetic_tests"],
            "scope": (
                "generic option mark-to-market plumbing only; "
                "not a production scenario distribution"
            ),
        }

    contract_path = out_dir / "horizon_repricing_api_contract_v1135.json"
    contract_path.write_text(
        json.dumps({
            "artifact_type": "signalforge_horizon_repricing_api_contract",
            "runtime_version": VERSION,
            "decision_date": DAY,
            "usable_core_repricer": selected_contract,
            "canary_coverage": coverage,
            "path_settlement_required_for_some_candidates": (
                coverage["requires_path_settlement"]
            ),
            "policy": {
                "expected_return_used_only_for_api_plumbing_test_spot": True,
                "production_scenario_model_built": False,
                "forecast_iv_transform_assumed": False,
                "risk_free_rate_policy_locked": False,
                "dividend_yield_policy_locked": False,
                "candidate_ranking_run": False,
                "strategy_family_eligibility_used": False,
            },
        }, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_horizon_repricing_api_canary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "attempted_callable_count": len(attempts),
        "usable_core_repricer_found": selected is not None,
        "selected_repricer": (
            selected["candidate"] if selected is not None else None
        ),
        "canary_coverage": coverage,
        "is_ready": is_ready,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "candidate_ranking_run": False,
            "scenario_distribution_built": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
            "keyword_hit_treated_as_repricer_proof": False,
            "callable_synthetic_validation_required": True,
        },
        "next_gate": next_gate,
        "attempts": str(attempts_path),
        "coverage": str(coverage_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "horizon_repricing_api_canary_summary_v1135.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {is_ready}", flush=True)
    print(f"decision:                     {decision}", flush=True)
    print(f"usable core repricer:         {selected is not None}", flush=True)
    print(f"path settlement required:     {coverage['requires_path_settlement']}", flush=True)
    print(f"warning_count:                {len(warnings)}", flush=True)
    for w in warnings:
        print(f"  WARNING: {w}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"next_gate:                     {next_gate}", flush=True)
    print(f"contract:                      {contract_path}", flush=True)
    print(f"attempts:                      {attempts_path}", flush=True)
    print(f"coverage:                      {coverage_path}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Horizon repricing API canary blocked: " + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
