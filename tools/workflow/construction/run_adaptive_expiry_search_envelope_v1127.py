from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.127"
DAY = "2026-08-27"

REQ_ROWS_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "signalforge_structure_search_request_rows_v1125.jsonl"
)
REQ_SUMMARY_REL = Path(
    "artifacts/current_run/04_construction_search_request_shadow_v1125/"
    "structure_search_request_stage_summary_v1125.json"
)
CHAIN_ROWS_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
CHAIN_SUMMARY_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "current_option_chain_materialization_summary_v1120.json"
)
V126_SUMMARY_REL = Path(
    "artifacts/current_run/04_construction_search_envelope_v1126/"
    "construction_search_envelope_summary_v1126.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_adaptive_expiry_search_envelope_v1127"
)

EXPECTED_REQUESTS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}

MOVE_MULTIPLIERS = (1.0, 1.5, 2.0)

# These are search-envelope diagnostics, not execution filters.
EXPIRY_POLICIES = {
    "nearest_1_7_90": {"mode": "nearest", "count": 1, "min_dte": 7, "max_dte": 90},
    "nearest_2_7_90": {"mode": "nearest", "count": 2, "min_dte": 7, "max_dte": 90},
    "nearest_3_7_90": {"mode": "nearest", "count": 3, "min_dte": 7, "max_dte": 90},
    "bracket_7_90": {"mode": "bracket", "count": 2, "min_dte": 7, "max_dte": 90},
    "nearest_2_7_120": {"mode": "nearest", "count": 2, "min_dte": 7, "max_dte": 120},
    "bracket_7_120": {"mode": "bracket", "count": 2, "min_dte": 7, "max_dte": 120},
}

# Optional diagnostic floor: when a move corridor lands between listed strikes,
# retain N nearest strikes per right/expiration around spot. This is NOT an
# execution or strategy-family rule; it is a discrete-grid robustness test.
STRIKE_FLOORS = (0, 1, 2)


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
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


def summarize(vals: list[int | float]) -> dict[str, Any]:
    if not vals:
        return {
            "count": 0, "min": None, "p25": None, "median": None,
            "p75": None, "p90": None, "p95": None, "max": None, "mean": None,
        }
    xs = sorted(float(v) for v in vals)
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
        return xs[lo] * (1.0 - w) + xs[hi] * w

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


def n_choose_k(n: int, k: int) -> int:
    if n < k:
        return 0
    if k == 0:
        return 1
    k = min(k, n - k)
    out = 1
    for i in range(1, k + 1):
        out = out * (n - k + i) // i
    return out


def infer_spot(rows: list[dict[str, Any]]) -> float | None:
    vals = [finite(r.get("underlying_price")) for r in rows]
    vals = [v for v in vals if v is not None and v > 0]
    return statistics.median(vals) if vals else None


def forecast_value(req: dict[str, Any], field: str) -> float | None:
    fc = req.get("forecast")
    if not isinstance(fc, dict):
        return None
    return finite(fc.get(field))


def expiration_inventory(rows: list[dict[str, Any]], min_dte: int, max_dte: int) -> list[dict[str, Any]]:
    by_exp = defaultdict(list)
    for r in rows:
        dte = r.get("dte")
        exp = r.get("expiration")
        if not isinstance(dte, int) or not exp:
            continue
        if min_dte <= dte <= max_dte:
            by_exp[(str(exp), dte)].append(r)

    out = []
    for (exp, dte), contracts in by_exp.items():
        out.append({
            "expiration": exp,
            "dte": dte,
            "contracts": contracts,
        })
    out.sort(key=lambda x: (x["dte"], x["expiration"]))
    return out


def choose_expirations(
    inventory: list[dict[str, Any]],
    horizon: int,
    mode: str,
    count: int,
) -> list[dict[str, Any]]:
    if not inventory:
        return []

    if mode == "nearest":
        ranked = sorted(
            inventory,
            key=lambda x: (
                abs(x["dte"] - horizon),
                0 if x["dte"] >= horizon else 1,
                x["dte"],
            ),
        )
        return ranked[:count]

    if mode == "bracket":
        below = [x for x in inventory if x["dte"] <= horizon]
        above = [x for x in inventory if x["dte"] >= horizon]

        selected = []
        if below:
            selected.append(max(below, key=lambda x: x["dte"]))
        if above:
            candidate = min(above, key=lambda x: x["dte"])
            if not selected or candidate["expiration"] != selected[0]["expiration"]:
                selected.append(candidate)

        if len(selected) < count:
            ranked = sorted(
                inventory,
                key=lambda x: (
                    abs(x["dte"] - horizon),
                    0 if x["dte"] >= horizon else 1,
                    x["dte"],
                ),
            )
            for x in ranked:
                if all(x["expiration"] != y["expiration"] for y in selected):
                    selected.append(x)
                if len(selected) >= count:
                    break
        return selected[:count]

    raise ValueError(f"unknown expiry mode: {mode}")


def apply_strike_corridor(
    selected_expiries: list[dict[str, Any]],
    spot: float,
    move: float,
    multiplier: float,
    nearest_floor: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    width = max(0.01, move * multiplier)
    lo = spot * max(0.0, 1.0 - width)
    hi = spot * (1.0 + width)

    selected = []
    selected_ids = set()
    corridor_count = 0
    floor_added = 0

    for exp_rec in selected_expiries:
        contracts = exp_rec["contracts"]

        corridor = [
            r for r in contracts
            if finite(r.get("strike")) is not None
            and lo <= float(r["strike"]) <= hi
        ]

        for r in corridor:
            cid = r.get("contract_id")
            if cid not in selected_ids:
                selected.append(r)
                selected_ids.add(cid)
                corridor_count += 1

        if nearest_floor > 0:
            for right in ("call", "put"):
                right_rows = [
                    r for r in contracts
                    if r.get("right") == right
                    and finite(r.get("strike")) is not None
                ]
                right_rows.sort(
                    key=lambda r: (
                        abs(float(r["strike"]) - spot),
                        float(r["strike"]),
                    )
                )
                for r in right_rows[:nearest_floor]:
                    cid = r.get("contract_id")
                    if cid not in selected_ids:
                        selected.append(r)
                        selected_ids.add(cid)
                        floor_added += 1

    return selected, {
        "strike_min": lo,
        "strike_max": hi,
        "corridor_contract_count": corridor_count,
        "nearest_strike_floor_added_count": floor_added,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    req_rows_path = repo / REQ_ROWS_REL
    req_summary_path = repo / REQ_SUMMARY_REL
    chain_rows_path = repo / CHAIN_ROWS_REL
    chain_summary_path = repo / CHAIN_SUMMARY_REL
    v126_summary_path = repo / V126_SUMMARY_REL

    for p in (req_rows_path, req_summary_path, chain_rows_path, chain_summary_path):
        if not p.is_file():
            raise RuntimeError(f"missing required input: {p}")

    req_summary = read_json(req_summary_path)
    chain_summary = read_json(chain_summary_path)

    if req_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.125 request surface is not ready")
    if chain_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.120 option chain is not ready")

    requests = [
        r for r in read_jsonl(req_rows_path)
        if str(r.get("decision_date") or "")[:10] == DAY
    ]
    chain = read_jsonl(chain_rows_path)

    if len(requests) != EXPECTED_REQUESTS:
        raise RuntimeError(f"request count {len(requests)} != {EXPECTED_REQUESTS}")

    symbols = sorted({str(r["symbol"]).upper() for r in requests})
    horizons = sorted({int(r["horizon_days"]) for r in requests})

    if len(symbols) != EXPECTED_SYMBOLS:
        raise RuntimeError(f"symbol count {len(symbols)} != {EXPECTED_SYMBOLS}")
    if set(horizons) != EXPECTED_HORIZONS:
        raise RuntimeError("horizon set mismatch")

    by_symbol = defaultdict(list)
    for row in chain:
        sym = str(row.get("symbol") or row.get("underlying_symbol") or "").upper()
        if sym:
            by_symbol[sym].append(row)

    missing_symbols = [s for s in symbols if s not in by_symbol]
    if missing_symbols:
        raise RuntimeError(f"{len(missing_symbols)} request symbols missing from chain")

    spots = {s: infer_spot(by_symbol[s]) for s in symbols}
    missing_spots = [s for s, v in spots.items() if v is None]
    if missing_spots:
        raise RuntimeError(f"{len(missing_spots)} symbols missing spot")

    fixed_v126 = read_json(v126_summary_path) if v126_summary_path.is_file() else None

    print("--- adaptive-expiry Construction search-envelope diagnostic v1.0.127 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"requests:                    {len(requests)}", flush=True)
    print(f"symbols:                     {len(symbols)}", flush=True)
    print(f"current contracts:           {len(chain):,}", flush=True)
    print("fixed continuous DTE bands:  DIAGNOSTICALLY REJECTED", flush=True)
    print("adaptive real expirations:   ENABLED", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("Construction grammar:        NOT INVOKED", flush=True)
    print("execution filtering:         NOT RUN", flush=True)
    print(flush=True)

    if fixed_v126 is not None:
        print("--- v1.0.126 fixed-envelope zero coverage ---", flush=True)
        for label, rec in sorted((fixed_v126.get("envelope_summary") or {}).items()):
            print(
                f"{label:<24} zero={rec.get('zero_contract_request_count')} "
                f"median={rec.get('contract_count', {}).get('median')} "
                f"p95={rec.get('contract_count', {}).get('p95')}",
                flush=True,
            )
        print()

    policy_counts = defaultdict(list)
    policy_expirations = defaultdict(list)
    policy_pair_combos = defaultdict(list)
    policy_four_combos = defaultdict(list)
    policy_zero_causes = defaultdict(Counter)
    policy_floor_added = defaultdict(list)

    detail = []

    for idx, req in enumerate(requests, 1):
        sym = str(req["symbol"]).upper()
        horizon = int(req["horizon_days"])
        spot = spots[sym]

        move = forecast_value(req, "expected_absolute_move")
        if move is None or not (0 <= move <= 1.0):
            raise RuntimeError(
                f"{req.get('request_id')}: invalid expected_absolute_move={move}"
            )

        req_detail = {
            "request_id": req.get("request_id"),
            "symbol": sym,
            "horizon_days": horizon,
            "spot": spot,
            "expected_absolute_move": move,
            "policies": {},
        }

        for expiry_name, cfg in EXPIRY_POLICIES.items():
            inv = expiration_inventory(
                by_symbol[sym],
                cfg["min_dte"],
                cfg["max_dte"],
            )
            chosen = choose_expirations(
                inv,
                horizon,
                cfg["mode"],
                cfg["count"],
            )

            for mult in MOVE_MULTIPLIERS:
                for floor_n in STRIKE_FLOORS:
                    label = (
                        f"{expiry_name}_move_{mult:g}x_floor_{floor_n}"
                    )

                    if not inv:
                        selected = []
                        strike_meta = {
                            "strike_min": None,
                            "strike_max": None,
                            "corridor_contract_count": 0,
                            "nearest_strike_floor_added_count": 0,
                        }
                        cause = "no_expiration_in_policy_range"
                    elif not chosen:
                        selected = []
                        strike_meta = {
                            "strike_min": None,
                            "strike_max": None,
                            "corridor_contract_count": 0,
                            "nearest_strike_floor_added_count": 0,
                        }
                        cause = "expiry_selection_empty"
                    else:
                        selected, strike_meta = apply_strike_corridor(
                            chosen,
                            spot,
                            move,
                            mult,
                            floor_n,
                        )
                        if not selected:
                            cause = "no_strike_in_corridor"
                        elif strike_meta["corridor_contract_count"] == 0:
                            cause = "covered_only_by_nearest_strike_floor"
                        else:
                            cause = "covered"

                    n = len(selected)
                    exp_count = len({
                        str(r.get("expiration"))
                        for r in selected
                        if r.get("expiration")
                    })

                    policy_counts[label].append(n)
                    policy_expirations[label].append(exp_count)
                    policy_pair_combos[label].append(n_choose_k(n, 2))
                    policy_four_combos[label].append(n_choose_k(n, 4))
                    policy_zero_causes[label][cause] += 1
                    policy_floor_added[label].append(
                        strike_meta["nearest_strike_floor_added_count"]
                    )

                    req_detail["policies"][label] = {
                        "eligible_expiration_count": len(inv),
                        "selected_expirations": [
                            {
                                "expiration": x["expiration"],
                                "dte": x["dte"],
                                "contract_count": len(x["contracts"]),
                            }
                            for x in chosen
                        ],
                        "strike_min": strike_meta["strike_min"],
                        "strike_max": strike_meta["strike_max"],
                        "corridor_contract_count": strike_meta["corridor_contract_count"],
                        "nearest_strike_floor_added_count": strike_meta[
                            "nearest_strike_floor_added_count"
                        ],
                        "contract_count": n,
                        "expiration_count": exp_count,
                        "blind_pair_combinations": n_choose_k(n, 2),
                        "blind_four_leg_combinations": n_choose_k(n, 4),
                        "coverage_cause": cause,
                    }

        detail.append(req_detail)

        if idx <= 10 or idx % 100 == 0 or idx == len(requests):
            print(
                f"[ADAPTIVE {idx:3}/{len(requests)}] "
                f"{sym:<6} h={horizon:>2} move={move}",
                flush=True,
            )

    summaries = {}
    for label in sorted(policy_counts):
        counts = policy_counts[label]
        causes = policy_zero_causes[label]
        summaries[label] = {
            "contract_count": summarize(counts),
            "expiration_count": summarize(policy_expirations[label]),
            "blind_pair_combinations": summarize(policy_pair_combos[label]),
            "blind_four_leg_combinations": summarize(policy_four_combos[label]),
            "nearest_strike_floor_added_count": summarize(policy_floor_added[label]),
            "zero_contract_request_count": sum(1 for x in counts if x == 0),
            "requests_over_100_contracts": sum(1 for x in counts if x > 100),
            "requests_over_250_contracts": sum(1 for x in counts if x > 250),
            "requests_over_500_contracts": sum(1 for x in counts if x > 500),
            "coverage_cause_counts": dict(causes),
        }

    full_coverage = []
    for label, rec in summaries.items():
        if rec["zero_contract_request_count"] == 0:
            full_coverage.append((
                rec["contract_count"]["median"],
                rec["contract_count"]["p95"],
                rec["contract_count"]["max"],
                rec["nearest_strike_floor_added_count"]["mean"],
                label,
            ))
    full_coverage.sort()
    advisory = full_coverage[0][4] if full_coverage else None

    # Diagnostic succeeds even if there is no full-coverage policy. That result
    # is a design finding, not a runtime/data blocker.
    warnings = []
    if advisory is None:
        warnings.append("no_adaptive_policy_achieves_full_request_coverage")
        next_gate = "DESIGN_SYMBOL_SPECIFIC_EXPIRY_OR_STRIKE_FALLBACK"
        decision = "ADAPTIVE_SEARCH_ENVELOPE_CHARACTERIZED_WITH_RESIDUAL_GAPS"
    else:
        next_gate = "GRAMMAR_AWARE_BOUNDED_CONSTRUCTION_SEARCH_PROTOTYPE"
        decision = "ADAPTIVE_SEARCH_ENVELOPE_FULL_COVERAGE_PROVEN"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    detail_path = out_dir / "adaptive_search_envelope_request_detail_v1127.jsonl"
    with detail_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in detail:
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")

    summary = {
        "artifact_type": "signalforge_adaptive_expiry_search_envelope_diagnostic",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "request_count": len(requests),
        "symbol_count": len(symbols),
        "current_chain_contract_count": len(chain),
        "fixed_v126_summary": str(v126_summary_path) if fixed_v126 is not None else None,
        "expiry_policies": EXPIRY_POLICIES,
        "move_multipliers": list(MOVE_MULTIPLIERS),
        "nearest_strike_floor_values": list(STRIKE_FLOORS),
        "policy_summary": summaries,
        "advisory_smallest_full_coverage_policy": advisory,
        "advisory_is_policy": False,
        "is_ready": True,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": [],
        "blocker_count": 0,
        "policy": {
            "fixed_continuous_dte_window_required": False,
            "adaptive_actual_expiration_selection": True,
            "nearest_strike_floor_is_diagnostic_only": True,
            "strategy_family_eligibility_used": False,
            "strategy_family_selected": False,
            "construction_grammar_invoked": False,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
        },
        "next_gate": next_gate,
        "detail_rows": str(detail_path),
    }

    summary_path = out_dir / "adaptive_search_envelope_summary_v1127.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- adaptive envelope compact ---", flush=True)
    for label in sorted(summaries):
        rec = summaries[label]
        c = rec["contract_count"]
        print(
            f"{label:<39} "
            f"med={c['median']:.1f} "
            f"p95={c['p95']:.1f} "
            f"max={c['max']:.0f} "
            f"zero={rec['zero_contract_request_count']} "
            f">250={rec['requests_over_250_contracts']}",
            flush=True,
        )

    print()
    print("--- compact result ---", flush=True)
    print("is_ready:                     True", flush=True)
    print(f"decision:                     {decision}", flush=True)
    print(f"advisory policy:              {advisory}", flush=True)
    print(f"warning_count:                {len(warnings)}", flush=True)
    for w in warnings:
        print(f"  WARNING: {w}", flush=True)
    print("blocker_count:                0", flush=True)
    print(f"next_gate:                    {next_gate}", flush=True)
    print(f"summary:                      {summary_path}", flush=True)
    print(f"detail:                       {detail_path}", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
