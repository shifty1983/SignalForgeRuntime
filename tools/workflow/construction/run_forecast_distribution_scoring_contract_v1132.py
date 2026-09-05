from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.132"
DAY = "2026-08-27"

REQ_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "signalforge_structure_search_request_rows_v1125.jsonl"
)
FORECAST_ROWS_REL = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148/"
    "signalforge_calibrated_forecast_replay_v148.jsonl"
)
CHAIN_ROWS_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
CANARY_ROWS_REL = Path(
    "artifacts/current_run/04_validator_canary_mismatch_reconciliation_v1131/"
    "validator_canary_reconciled_rows_v1131.jsonl"
)
CANARY_SUMMARY_REL = Path(
    "artifacts/current_run/04_validator_canary_mismatch_reconciliation_v1131/"
    "validator_canary_mismatch_reconciliation_summary_v1131.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_forecast_distribution_scoring_contract_v1132"
)

FORECAST_FIELDS = (
    "probability_up",
    "expected_return",
    "expected_absolute_move",
    "realized_volatility",
    "implied_volatility_change",
    "iv_realized_spread",
    "skew_forecast",
    "term_structure_forecast",
    "upside_tail",
    "downside_tail",
    "drawdown_before_upside",
)

SEARCH_ROOTS_REL = (
    Path("src/signalforge"),
    Path("artifacts/current_run/02_forecast"),
)

PRICING_TERMS = (
    "black_scholes",
    "black-scholes",
    "bsm",
    "option_price",
    "option_pric",
    "theoretical_price",
    "theoretical_value",
    "mark_to_market",
    "mark-to-market",
    "reprice",
    "repricing",
    "payoff",
    "intrinsic_value",
)

FIELD_TERMS = set(FORECAST_FIELDS)

MAX_TEXT_FILE_BYTES = 5_000_000
MAX_CONTEXTS_PER_TERM = 20


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: row is not object")
            rows.append(obj)
    return rows


def finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def summarize(vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {
            "count": 0, "min": None, "p25": None, "median": None,
            "p75": None, "p90": None, "p95": None, "max": None, "mean": None,
        }

    xs = sorted(vals)
    n = len(xs)

    def q(frac: float) -> float:
        if n == 1:
            return xs[0]
        pos = frac * (n - 1)
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        if lo == hi:
            return xs[lo]
        w = pos - lo
        return xs[lo] * (1 - w) + xs[hi] * w

    return {
        "count": n,
        "min": xs[0],
        "p25": q(0.25),
        "median": q(0.50),
        "p75": q(0.75),
        "p90": q(0.90),
        "p95": q(0.95),
        "max": xs[-1],
        "mean": sum(xs) / n,
    }


def normalized_token(v: Any) -> str | None:
    if v is None:
        return None
    raw = getattr(v, "value", v)
    s = str(raw).strip().lower()
    if "." in s:
        s = s.rsplit(".", 1)[-1]
    return s


def parse_date(v: Any) -> date | None:
    if v is None:
        return None
    s = str(v)[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def forecast_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out = {}
    for field in FORECAST_FIELDS:
        vals = []
        for r in rows:
            fc = r.get("forecast")
            if isinstance(fc, dict):
                x = finite(fc.get(field))
                if x is not None:
                    vals.append(x)
        out[field] = summarize(vals)
    return out


def two_point_moment_solution(
    probability_up: float,
    expected_return: float,
    expected_absolute_move: float,
) -> dict[str, Any]:
    """
    Diagnostic only.

    If the three fields have their literal statistical meanings, a minimal
    two-point return distribution can be solved exactly:

        P(R = +u) = p
        P(R = -d) = 1-p

        E[R]   = mu
        E[|R|] = a

    u = (a + mu) / (2p)
    d = (a - mu) / (2(1-p))

    This is NOT proposed as the production forecast distribution. It is used
    only to test whether the observed field scales are mutually coherent.
    """
    p = probability_up
    mu = expected_return
    a = expected_absolute_move

    if not (0 < p < 1):
        return {"is_valid": False, "reason": "probability_up_not_strictly_between_0_and_1"}
    if a < 0:
        return {"is_valid": False, "reason": "expected_absolute_move_negative"}

    u = (a + mu) / (2 * p)
    d = (a - mu) / (2 * (1 - p))

    valid = u >= 0 and d >= 0
    return {
        "is_valid": valid,
        "up_return": u,
        "down_return_magnitude": d,
        "reconstructed_expected_return": p * u - (1 - p) * d,
        "reconstructed_expected_absolute_move": p * u + (1 - p) * d,
        "reason": None if valid else "moment_solution_implies_negative_branch_magnitude",
    }


def field_semantic_evidence(repo: Path) -> dict[str, list[dict[str, Any]]]:
    results = {term: [] for term in FORECAST_FIELDS}
    seen = set()

    for rel in SEARCH_ROOTS_REL:
        root = repo / rel
        if not root.exists():
            continue

        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in {
                ".py", ".ps1", ".json", ".md", ".txt", ".yaml", ".yml", ".toml"
            }:
                continue
            try:
                if path.stat().st_size > MAX_TEXT_FILE_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            lines = text.splitlines()
            for i, line in enumerate(lines):
                low = line.lower()
                for term in FORECAST_FIELDS:
                    if term not in low:
                        continue
                    if len(results[term]) >= MAX_CONTEXTS_PER_TERM:
                        continue

                    key = (term, str(path), i)
                    if key in seen:
                        continue
                    seen.add(key)

                    start = max(0, i - 2)
                    end = min(len(lines), i + 3)
                    results[term].append({
                        "path": str(path),
                        "relative": str(path.relative_to(repo)),
                        "line_number": i + 1,
                        "context": lines[start:end],
                    })
    return results


def pricing_capability_inventory(repo: Path) -> dict[str, Any]:
    hits = defaultdict(list)

    for rel in SEARCH_ROOTS_REL:
        root = repo / rel
        if not root.exists():
            continue

        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in {
                ".py", ".ps1", ".json", ".md", ".txt", ".yaml", ".yml"
            }:
                continue
            try:
                if path.stat().st_size > MAX_TEXT_FILE_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            low_text = text.lower()
            matched = [t for t in PRICING_TERMS if t in low_text]
            if not matched:
                continue

            lines = text.splitlines()
            for term in matched:
                if len(hits[term]) >= MAX_CONTEXTS_PER_TERM:
                    continue
                for i, line in enumerate(lines):
                    if term in line.lower():
                        hits[term].append({
                            "path": str(path),
                            "relative": str(path.relative_to(repo)),
                            "line_number": i + 1,
                            "line": line.strip(),
                        })
                        if len(hits[term]) >= MAX_CONTEXTS_PER_TERM:
                            break

    files = sorted({
        h["relative"]
        for values in hits.values()
        for h in values
    })

    return {
        "term_hits": dict(hits),
        "matching_file_count": len(files),
        "matching_files": files,
    }


def structure_expiry_profile(
    canary_rows: list[dict[str, Any]],
    chain_by_contract: dict[str, dict[str, Any]],
    req_by_id: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    profiles = []

    relation_counts = Counter()
    family_relation_counts = defaultdict(Counter)
    missing_chain_legs = 0

    for row in canary_rows:
        family = row.get("family_id")
        request_id = row.get("request_id")
        req = req_by_id.get(str(request_id), {})
        horizon = int(req.get("horizon_days") or 0)
        decision = parse_date(req.get("decision_date")) or date.fromisoformat(DAY)
        horizon_date = decision + timedelta(days=horizon)

        structure = row.get("structure") or {}
        legs = structure.get("legs") or []

        expirations = []
        dtes = []
        leg_contracts = []

        for leg in legs:
            cid = leg.get("contract_id")
            physical = chain_by_contract.get(str(cid))
            if physical is None:
                missing_chain_legs += 1
                continue
            exp = parse_date(physical.get("expiration"))
            if exp is not None:
                expirations.append(exp)
            if isinstance(physical.get("dte"), int):
                dtes.append(physical["dte"])
            leg_contracts.append({
                "contract_id": cid,
                "expiration": str(physical.get("expiration")),
                "dte": physical.get("dte"),
                "right": physical.get("right"),
                "strike": physical.get("strike"),
                "bid": physical.get("bid"),
                "ask": physical.get("ask"),
                "mid_price": physical.get("mid_price"),
                "implied_volatility": physical.get("implied_volatility"),
            })

        unique_exp = sorted(set(expirations))

        if not unique_exp:
            relation = "missing_expiration"
        elif len(unique_exp) == 1:
            exp = unique_exp[0]
            if exp < horizon_date:
                relation = "single_expiry_before_forecast_horizon"
            elif exp == horizon_date:
                relation = "single_expiry_equals_forecast_horizon"
            else:
                relation = "single_expiry_after_forecast_horizon"
        else:
            near = unique_exp[0]
            far = unique_exp[-1]
            if horizon_date < near:
                relation = "cross_expiry_horizon_before_both_expiries"
            elif horizon_date == near:
                relation = "cross_expiry_horizon_at_near_expiry"
            elif near < horizon_date < far:
                relation = "cross_expiry_horizon_between_expiries"
            elif horizon_date == far:
                relation = "cross_expiry_horizon_at_far_expiry"
            else:
                relation = "cross_expiry_horizon_after_both_expiries"

        relation_counts[relation] += 1
        family_relation_counts[str(family)][relation] += 1

        profiles.append({
            "family_id": family,
            "request_id": request_id,
            "symbol": req.get("symbol"),
            "horizon_days": horizon,
            "horizon_date": horizon_date.isoformat(),
            "expiration_count": len(unique_exp),
            "expirations": [x.isoformat() for x in unique_exp],
            "dtes": dtes,
            "horizon_expiry_relation": relation,
            "leg_contracts": leg_contracts,
        })

    return profiles, {
        "relation_counts": dict(relation_counts),
        "family_relation_counts": {
            k: dict(v) for k, v in family_relation_counts.items()
        },
        "missing_chain_leg_count": missing_chain_legs,
    }


def entry_cashflow_diagnostic(
    profiles: list[dict[str, Any]],
    canary_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    by_key = {
        (r.get("family_id"), r.get("request_id")): r
        for r in canary_rows
    }

    rows = []
    missing_price_legs = 0

    for profile in profiles:
        source = by_key[(profile["family_id"], profile["request_id"])]
        structure = source.get("structure") or {}
        legs = structure.get("legs") or []

        physical_by_id = {
            x["contract_id"]: x
            for x in profile["leg_contracts"]
        }

        mid_cashflow = 0.0
        conservative_cashflow = 0.0
        usable = True

        for leg in legs:
            cid = leg.get("contract_id")
            p = physical_by_id.get(cid)
            if not p:
                usable = False
                missing_price_legs += 1
                continue

            qty = finite(leg.get("quantity"))
            side = normalized_token(leg.get("side"))
            mid = finite(p.get("mid_price"))
            bid = finite(p.get("bid"))
            ask = finite(p.get("ask"))

            if qty is None or mid is None or bid is None or ask is None:
                usable = False
                missing_price_legs += 1
                continue

            # Positive cashflow means cash received at entry.
            if side in {"short", "sell"}:
                mid_cashflow += qty * mid
                conservative_cashflow += qty * bid
            elif side in {"long", "buy"}:
                mid_cashflow -= qty * mid
                conservative_cashflow -= qty * ask
            else:
                usable = False

        rows.append({
            "family_id": profile["family_id"],
            "request_id": profile["request_id"],
            "is_entry_cashflow_computable": usable,
            "mid_entry_cashflow_per_unit": mid_cashflow if usable else None,
            "conservative_entry_cashflow_per_unit": (
                conservative_cashflow if usable else None
            ),
        })

    return {
        "rows": rows,
        "fully_computable_count": sum(
            1 for r in rows if r["is_entry_cashflow_computable"]
        ),
        "missing_price_leg_count": missing_price_legs,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    paths = {
        "requests": repo / REQ_ROWS_REL,
        "forecast": repo / FORECAST_ROWS_REL,
        "chain": repo / CHAIN_ROWS_REL,
        "canary_rows": repo / CANARY_ROWS_REL,
        "canary_summary": repo / CANARY_SUMMARY_REL,
    }
    for label, p in paths.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    canary_summary = read_json(paths["canary_summary"])
    if canary_summary.get("decision") != "VALIDATOR_CANARY_MISMATCHES_RECONCILED":
        raise RuntimeError("v1.0.131 canary is not accepted")

    requests = read_jsonl(paths["requests"])
    req_by_id = {str(r["request_id"]): r for r in requests}

    forecast_rows = [
        r for r in read_jsonl(paths["forecast"])
        if str(r.get("decision_date") or "")[:10] == DAY
    ]
    if len(forecast_rows) != 965:
        raise RuntimeError(f"current calibrated forecast rows={len(forecast_rows)} != 965")

    chain = read_jsonl(paths["chain"])
    chain_by_contract = {
        str(r["contract_id"]): r
        for r in chain
        if r.get("contract_id")
    }

    canary_rows = read_jsonl(paths["canary_rows"])
    if len(canary_rows) < 20:
        raise RuntimeError(f"expected at least 20 reconciled canary structures, found {len(canary_rows)}")

    print("--- forecast-distribution candidate-scoring contract design v1.0.132 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"calibrated forecast rows:    {len(forecast_rows)}", flush=True)
    print(f"validated canary structures: {len(canary_rows)}", flush=True)
    print(f"current chain contracts:     {len(chain):,}", flush=True)
    print("candidate ranking:           NOT RUN", flush=True)
    print("full candidate materialize:  NOT RUN", flush=True)
    print("Execution adjustment:        NOT RUN", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print()

    stats = forecast_stats(forecast_rows)

    print("--- calibrated Forecast scale ---", flush=True)
    for field in FORECAST_FIELDS:
        s = stats[field]
        print(
            f"{field:<28} "
            f"n={s['count']:>3} "
            f"min={s['min']} "
            f"median={s['median']} "
            f"p95={s['p95']} "
            f"max={s['max']}",
            flush=True,
        )

    moment_rows = []
    moment_invalid = []
    for r in forecast_rows:
        fc = r.get("forecast") or {}
        p = finite(fc.get("probability_up"))
        mu = finite(fc.get("expected_return"))
        a = finite(fc.get("expected_absolute_move"))
        if p is None or mu is None or a is None:
            moment_invalid.append({
                "symbol": r.get("symbol"),
                "horizon_days": r.get("horizon_days"),
                "reason": "missing_input",
            })
            continue

        solution = two_point_moment_solution(p, mu, a)
        row = {
            "symbol": r.get("symbol"),
            "horizon_days": r.get("horizon_days"),
            "probability_up": p,
            "expected_return": mu,
            "expected_absolute_move": a,
            **solution,
        }
        moment_rows.append(row)
        if not solution["is_valid"]:
            moment_invalid.append(row)

    valid_moments = [r for r in moment_rows if r["is_valid"]]

    print()
    print("--- minimal moment-consistency diagnostic ---", flush=True)
    print(f"rows solved:                  {len(moment_rows)}", flush=True)
    print(f"valid nonnegative branches:   {len(valid_moments)}", flush=True)
    print(f"invalid rows:                 {len(moment_invalid)}", flush=True)
    if valid_moments:
        print(
            f"up-return stats:              "
            f"{summarize([r['up_return'] for r in valid_moments])}",
            flush=True,
        )
        print(
            f"down-return magnitude stats:  "
            f"{summarize([r['down_return_magnitude'] for r in valid_moments])}",
            flush=True,
        )

    print()
    print("scan forecast semantic evidence...", flush=True)
    semantic_evidence = field_semantic_evidence(repo)
    evidence_counts = {
        k: len(v) for k, v in semantic_evidence.items()
    }
    print(f"semantic evidence counts:     {evidence_counts}", flush=True)

    print()
    print("scan existing pricing/repricing capability...", flush=True)
    pricing_inventory = pricing_capability_inventory(repo)
    print(
        f"pricing/repricing files:      "
        f"{pricing_inventory['matching_file_count']}",
        flush=True,
    )
    for rel in pricing_inventory["matching_files"][:30]:
        print(f"  {rel}", flush=True)

    profiles, expiry_summary = structure_expiry_profile(
        canary_rows, chain_by_contract, req_by_id
    )

    print()
    print("--- forecast-horizon vs structure-expiry relation ---", flush=True)
    print(f"relations:                    {expiry_summary['relation_counts']}", flush=True)
    print(f"missing chain legs:           {expiry_summary['missing_chain_leg_count']}", flush=True)

    cashflow = entry_cashflow_diagnostic(profiles, canary_rows)

    print()
    print("--- entry economics availability ---", flush=True)
    print(
        f"entry cashflow computable:    "
        f"{cashflow['fully_computable_count']}/{len(canary_rows)}",
        flush=True,
    )
    print(f"missing price legs:           {cashflow['missing_price_leg_count']}", flush=True)

    blockers = []
    warnings = []

    if len(valid_moments) != 965:
        blockers.append(
            "probability_up_expected_return_expected_absolute_move_not_jointly_moment_coherent"
        )

    if expiry_summary["missing_chain_leg_count"]:
        blockers.append("validated_canary_leg_missing_from_current_chain")

    if cashflow["fully_computable_count"] != len(canary_rows):
        blockers.append("entry_cashflow_not_computable_for_all_canary_structures")

    # Expiry-payoff-only scoring is authorized ONLY if all legs expire exactly at
    # the forecast horizon. This will generally be false and is intentionally
    # surfaced as a design fact, not a data failure.
    expiry_payoff_only_safe = (
        expiry_summary["relation_counts"].get(
            "single_expiry_equals_forecast_horizon", 0
        ) == len(canary_rows)
    )

    if not expiry_payoff_only_safe:
        warnings.append(
            "terminal_intrinsic_payoff_only_scoring_is_not_valid_for_general_candidate_set"
        )

    repricing_capability_found = (
        pricing_inventory["matching_file_count"] > 0
    )

    # The correct next gate is a scenario repricing canary if existing pricing
    # capability exists; otherwise build a dedicated mark-to-market pricer.
    if blockers:
        decision = "FORECAST_DISTRIBUTION_SCORING_CONTRACT_BLOCKED"
        next_gate = "RESOLVE_SCORING_CONTRACT_BLOCKERS"
        is_ready = False
    else:
        decision = "FORECAST_DISTRIBUTION_SCORING_CONTRACT_CHARACTERIZED"
        next_gate = (
            "BIND_EXISTING_OPTION_REPRICER_TO_FORECAST_SCENARIOS"
            if repricing_capability_found
            else "BUILD_FORECAST_SCENARIO_OPTION_REPRICER_CANARY"
        )
        is_ready = True

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    moment_path = out_dir / "forecast_minimal_moment_consistency_v1132.jsonl"
    with moment_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in moment_rows:
            f.write(json.dumps(row, sort_keys=True) + "\n")

    profile_path = out_dir / "canary_expiry_profile_v1132.jsonl"
    with profile_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in profiles:
            f.write(json.dumps(row, sort_keys=True, default=str) + "\n")

    semantic_path = out_dir / "forecast_field_semantic_evidence_v1132.json"
    semantic_path.write_text(
        json.dumps(semantic_evidence, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    pricing_path = out_dir / "pricing_repricing_capability_inventory_v1132.json"
    pricing_path.write_text(
        json.dumps(pricing_inventory, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    cashflow_path = out_dir / "canary_entry_cashflow_diagnostic_v1132.json"
    cashflow_path.write_text(
        json.dumps(cashflow, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_forecast_distribution_candidate_scoring_contract_design",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "forecast_row_count": len(forecast_rows),
        "canary_structure_count": len(canary_rows),
        "forecast_field_stats": stats,
        "minimal_moment_consistency": {
            "input_fields": [
                "probability_up",
                "expected_return",
                "expected_absolute_move",
            ],
            "row_count": len(moment_rows),
            "valid_row_count": len(valid_moments),
            "invalid_row_count": len(moment_invalid),
            "diagnostic_only": True,
            "production_distribution_authorized": False,
        },
        "semantic_evidence_counts": evidence_counts,
        "semantic_evidence": str(semantic_path),
        "pricing_repricing_capability": str(pricing_path),
        "pricing_repricing_matching_file_count": pricing_inventory["matching_file_count"],
        "repricing_capability_found": repricing_capability_found,
        "expiry_profile": expiry_summary,
        "expiry_profile_rows": str(profile_path),
        "entry_cashflow_diagnostic": str(cashflow_path),
        "entry_cashflow_computable_count": cashflow["fully_computable_count"],
        "terminal_intrinsic_payoff_only_scoring_authorized": expiry_payoff_only_safe,
        "is_ready": is_ready,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "candidate_ranking_run": False,
            "production_forecast_distribution_invented": False,
            "black_scholes_assumed_without_binding": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
            "cross_expiry_structures_require_path_or_mark_to_market_model": True,
            "entry_quotes_are_current_physical_quotes": True,
        },
        "next_gate": next_gate,
        "moment_rows": str(moment_path),
    }

    summary_path = out_dir / "forecast_distribution_scoring_contract_summary_v1132.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- scoring contract compact ---", flush=True)
    print(f"moment coherent rows:          {len(valid_moments)}/965", flush=True)
    print(
        f"entry economics computable:   "
        f"{cashflow['fully_computable_count']}/{len(canary_rows)}",
        flush=True,
    )
    print(
        f"terminal intrinsic only safe: {expiry_payoff_only_safe}",
        flush=True,
    )
    print(
        f"existing repricer evidence:    "
        f"{repricing_capability_found} "
        f"({pricing_inventory['matching_file_count']} files)",
        flush=True,
    )
    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {is_ready}", flush=True)
    print(f"decision:                     {decision}", flush=True)
    print(f"warning_count:                {len(warnings)}", flush=True)
    for w in warnings:
        print(f"  WARNING: {w}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"next_gate:                     {next_gate}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)
    print(f"semantic evidence:             {semantic_path}", flush=True)
    print(f"pricing inventory:             {pricing_path}", flush=True)
    print(f"expiry profiles:               {profile_path}", flush=True)
    print(f"entry cashflow:                {cashflow_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Forecast-distribution scoring contract design blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
