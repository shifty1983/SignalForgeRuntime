from __future__ import annotations

import argparse
import json
import math
import shutil
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.128"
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
ADAPTIVE_SUMMARY_REL = Path(
    "artifacts/current_run/04_adaptive_expiry_search_envelope_v1127/"
    "adaptive_search_envelope_summary_v1127.json"
)

ENGINE_REL = Path(
    "src/signalforge/engines/construction/streaming_construction_v1546.py"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_grammar_aware_bounded_construction_topology_v1128"
)

EXPECTED_REQUESTS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

EXPECTED_GRAMMAR = (
    "bear_call_credit_spread",
    "bear_call_debit_spread",
    "bear_put_debit_spread",
    "bull_call_debit_spread",
    "bull_put_credit_spread",
    "bull_put_debit_spread",
    "calendar_spread",
    "call_calendar_spread",
    "call_credit_spread",
    "call_diagonal_spread",
    "diagonal_spread",
    "iron_butterfly",
    "iron_condor",
    "long_call",
    "long_put",
    "long_straddle",
    "long_strangle",
    "put_calendar_spread",
    "put_credit_spread",
    "put_diagonal_spread",
    "short_straddle",
    "short_strangle",
)

CROSS_EXPIRY = {
    "calendar_spread",
    "call_calendar_spread",
    "put_calendar_spread",
    "diagonal_spread",
    "call_diagonal_spread",
    "put_diagonal_spread",
}

CALL_VERTICALS = {
    "bear_call_credit_spread",
    "bear_call_debit_spread",
    "bull_call_debit_spread",
    "call_credit_spread",
}

PUT_VERTICALS = {
    "bear_put_debit_spread",
    "bull_put_credit_spread",
    "bull_put_debit_spread",
    "put_credit_spread",
}

LONG_SINGLE = {"long_call", "long_put"}
STRADDLES = {"long_straddle", "short_straddle"}
STRANGLES = {"long_strangle", "short_strangle"}

# Bounded local geometry rules. These are search-topology limits, not
# eligibility gates and not execution filters.
VERTICAL_MAX_STRIKE_STEPS = 3
STRANGLE_ANCHORS_PER_SIDE = 3
IRON_BUTTERFLY_CENTERS = 3
IRON_BUTTERFLY_WINGS_PER_SIDE = 2
IRON_CONDOR_SHORT_ANCHORS_PER_SIDE = 3
IRON_CONDOR_WINGS_PER_SIDE = 2
DIAGONAL_MAX_CROSS_EXPIRY_NEIGHBORS = 3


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


def forecast_value(req: dict[str, Any], field: str) -> float:
    fc = req.get("forecast")
    if not isinstance(fc, dict):
        raise RuntimeError(f"{req.get('request_id')}: missing forecast object")
    v = finite(fc.get(field))
    if v is None:
        raise RuntimeError(f"{req.get('request_id')}: missing numeric {field}")
    return v


def infer_spot(rows: list[dict[str, Any]]) -> float:
    vals = [finite(r.get("underlying_price")) for r in rows]
    vals = [v for v in vals if v is not None and v > 0]
    if not vals:
        raise RuntimeError("no underlying price")
    return statistics.median(vals)


def expiry_inventory(rows: list[dict[str, Any]], max_dte: int = 90) -> list[dict[str, Any]]:
    by_exp = defaultdict(list)
    for r in rows:
        dte = r.get("dte")
        exp = r.get("expiration")
        if not isinstance(dte, int) or not exp:
            continue
        if 7 <= dte <= max_dte:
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


def nearest_expiries(inv: list[dict[str, Any]], horizon: int, count: int) -> list[dict[str, Any]]:
    ranked = sorted(
        inv,
        key=lambda x: (
            abs(x["dte"] - horizon),
            0 if x["dte"] >= horizon else 1,
            x["dte"],
        ),
    )
    return ranked[:count]


def bounded_contracts(
    expiries: list[dict[str, Any]],
    spot: float,
    expected_move: float,
    floor_per_right: int = 1,
) -> list[dict[str, Any]]:
    lo = spot * max(0.0, 1.0 - max(0.01, expected_move))
    hi = spot * (1.0 + max(0.01, expected_move))

    out = []
    seen = set()

    for exp in expiries:
        contracts = exp["contracts"]

        corridor = [
            r for r in contracts
            if finite(r.get("strike")) is not None
            and lo <= float(r["strike"]) <= hi
        ]
        for r in corridor:
            cid = r.get("contract_id")
            if cid not in seen:
                seen.add(cid)
                out.append(r)

        for right in ("call", "put"):
            rr = [
                r for r in contracts
                if r.get("right") == right
                and finite(r.get("strike")) is not None
            ]
            rr.sort(
                key=lambda r: (
                    abs(float(r["strike"]) - spot),
                    float(r["strike"]),
                )
            )
            for r in rr[:floor_per_right]:
                cid = r.get("contract_id")
                if cid not in seen:
                    seen.add(cid)
                    out.append(r)

    return out


def group_exp_right(rows: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    groups = defaultdict(list)
    for r in rows:
        exp = str(r.get("expiration") or "")
        right = str(r.get("right") or "")
        if exp and right in {"call", "put"} and finite(r.get("strike")) is not None:
            groups[(exp, right)].append(r)
    for k in groups:
        groups[k].sort(key=lambda r: float(r["strike"]))
    return groups


def vertical_count(rows: list[dict[str, Any]], right: str) -> int:
    groups = group_exp_right(rows)
    total = 0
    for (exp, rr), contracts in groups.items():
        if rr != right:
            continue
        n = len(contracts)
        for i in range(n):
            total += min(VERTICAL_MAX_STRIKE_STEPS, max(0, n - i - 1))
    return total


def straddle_count(rows: list[dict[str, Any]]) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({k[0] for k in groups})
    total = 0
    for exp in expiries:
        calls = {float(r["strike"]) for r in groups.get((exp, "call"), [])}
        puts = {float(r["strike"]) for r in groups.get((exp, "put"), [])}
        total += len(calls & puts)
    return total


def strangle_count(rows: list[dict[str, Any]], spot: float, move: float) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({k[0] for k in groups})
    lower_anchor = spot * (1.0 - move)
    upper_anchor = spot * (1.0 + move)
    total = 0

    for exp in expiries:
        puts = [
            r for r in groups.get((exp, "put"), [])
            if float(r["strike"]) < spot
        ]
        calls = [
            r for r in groups.get((exp, "call"), [])
            if float(r["strike"]) > spot
        ]
        puts.sort(key=lambda r: abs(float(r["strike"]) - lower_anchor))
        calls.sort(key=lambda r: abs(float(r["strike"]) - upper_anchor))
        p = puts[:STRANGLE_ANCHORS_PER_SIDE]
        c = calls[:STRANGLE_ANCHORS_PER_SIDE]
        total += len(p) * len(c)
    return total


def iron_butterfly_count(rows: list[dict[str, Any]], spot: float) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({k[0] for k in groups})
    total = 0

    for exp in expiries:
        calls = groups.get((exp, "call"), [])
        puts = groups.get((exp, "put"), [])

        call_by_strike = {float(r["strike"]): r for r in calls}
        put_by_strike = {float(r["strike"]): r for r in puts}
        centers = sorted(
            set(call_by_strike) & set(put_by_strike),
            key=lambda s: abs(s - spot),
        )[:IRON_BUTTERFLY_CENTERS]

        put_strikes = sorted(put_by_strike)
        call_strikes = sorted(call_by_strike)

        for center in centers:
            lower = [s for s in put_strikes if s < center]
            upper = [s for s in call_strikes if s > center]
            lower = sorted(lower, reverse=True)[:IRON_BUTTERFLY_WINGS_PER_SIDE]
            upper = sorted(upper)[:IRON_BUTTERFLY_WINGS_PER_SIDE]
            total += len(lower) * len(upper)

    return total


def iron_condor_count(rows: list[dict[str, Any]], spot: float, move: float) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({k[0] for k in groups})
    lower_anchor = spot * (1.0 - move)
    upper_anchor = spot * (1.0 + move)
    total = 0

    for exp in expiries:
        puts = groups.get((exp, "put"), [])
        calls = groups.get((exp, "call"), [])

        short_puts = [r for r in puts if float(r["strike"]) < spot]
        short_calls = [r for r in calls if float(r["strike"]) > spot]

        short_puts.sort(key=lambda r: abs(float(r["strike"]) - lower_anchor))
        short_calls.sort(key=lambda r: abs(float(r["strike"]) - upper_anchor))

        short_puts = short_puts[:IRON_CONDOR_SHORT_ANCHORS_PER_SIDE]
        short_calls = short_calls[:IRON_CONDOR_SHORT_ANCHORS_PER_SIDE]

        for sp in short_puts:
            spk = float(sp["strike"])
            put_wings = [
                r for r in puts if float(r["strike"]) < spk
            ]
            put_wings.sort(key=lambda r: spk - float(r["strike"]))
            put_wings = put_wings[:IRON_CONDOR_WINGS_PER_SIDE]

            for sc in short_calls:
                sck = float(sc["strike"])
                if spk >= sck:
                    continue
                call_wings = [
                    r for r in calls if float(r["strike"]) > sck
                ]
                call_wings.sort(key=lambda r: float(r["strike"]) - sck)
                call_wings = call_wings[:IRON_CONDOR_WINGS_PER_SIDE]

                total += len(put_wings) * len(call_wings)

    return total


def calendar_count(rows: list[dict[str, Any]], right: str | None) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({k[0] for k in groups})
    if len(expiries) < 2:
        return 0

    total = 0
    for i in range(len(expiries) - 1):
        for j in range(i + 1, len(expiries)):
            e1, e2 = expiries[i], expiries[j]
            rights = (right,) if right else ("call", "put")
            for rr in rights:
                s1 = {float(r["strike"]) for r in groups.get((e1, rr), [])}
                s2 = {float(r["strike"]) for r in groups.get((e2, rr), [])}
                total += len(s1 & s2)
    return total


def diagonal_count(rows: list[dict[str, Any]], right: str | None) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({k[0] for k in groups})
    if len(expiries) < 2:
        return 0

    total = 0
    for i in range(len(expiries) - 1):
        for j in range(i + 1, len(expiries)):
            e1, e2 = expiries[i], expiries[j]
            rights = (right,) if right else ("call", "put")
            for rr in rights:
                near = groups.get((e1, rr), [])
                far = groups.get((e2, rr), [])
                if not near or not far:
                    continue

                far_sorted = sorted(far, key=lambda r: float(r["strike"]))
                for nr in near:
                    nk = float(nr["strike"])
                    ranked = sorted(
                        far_sorted,
                        key=lambda r: (
                            abs(float(r["strike"]) - nk),
                            float(r["strike"]),
                        )
                    )
                    total += min(
                        DIAGONAL_MAX_CROSS_EXPIRY_NEIGHBORS,
                        len(ranked),
                    )
    return total


def grammar_count(
    grammar: str,
    single_rows: list[dict[str, Any]],
    cross_rows: list[dict[str, Any]],
    spot: float,
    move: float,
) -> int:
    if grammar == "long_call":
        return sum(r.get("right") == "call" for r in single_rows)
    if grammar == "long_put":
        return sum(r.get("right") == "put" for r in single_rows)

    if grammar in CALL_VERTICALS:
        return vertical_count(single_rows, "call")
    if grammar in PUT_VERTICALS:
        return vertical_count(single_rows, "put")

    if grammar in STRADDLES:
        return straddle_count(single_rows)
    if grammar in STRANGLES:
        return strangle_count(single_rows, spot, move)

    if grammar == "iron_butterfly":
        return iron_butterfly_count(single_rows, spot)
    if grammar == "iron_condor":
        return iron_condor_count(single_rows, spot, move)

    if grammar == "call_calendar_spread":
        return calendar_count(cross_rows, "call")
    if grammar == "put_calendar_spread":
        return calendar_count(cross_rows, "put")
    if grammar == "calendar_spread":
        return calendar_count(cross_rows, None)

    if grammar == "call_diagonal_spread":
        return diagonal_count(cross_rows, "call")
    if grammar == "put_diagonal_spread":
        return diagonal_count(cross_rows, "put")
    if grammar == "diagonal_spread":
        return diagonal_count(cross_rows, None)

    raise RuntimeError(f"unclassified grammar: {grammar}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    req_rows_path = repo / REQ_ROWS_REL
    req_summary_path = repo / REQ_SUMMARY_REL
    chain_rows_path = repo / CHAIN_ROWS_REL
    chain_summary_path = repo / CHAIN_SUMMARY_REL
    adaptive_summary_path = repo / ADAPTIVE_SUMMARY_REL
    engine_path = repo / ENGINE_REL

    for p in (
        req_rows_path,
        req_summary_path,
        chain_rows_path,
        chain_summary_path,
        adaptive_summary_path,
        engine_path,
    ):
        if not p.is_file():
            raise RuntimeError(f"missing required input: {p}")

    req_summary = read_json(req_summary_path)
    chain_summary = read_json(chain_summary_path)
    adaptive_summary = read_json(adaptive_summary_path)

    if req_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.125 request surface is not ready")
    if chain_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.120 current chain is not ready")
    if adaptive_summary.get("decision") != "ADAPTIVE_SEARCH_ENVELOPE_FULL_COVERAGE_PROVEN":
        raise RuntimeError("v1.0.127 adaptive envelope is not accepted")

    engine_text = engine_path.read_text(encoding="utf-8", errors="ignore")
    grammar_present = {
        g: (g in engine_text)
        for g in EXPECTED_GRAMMAR
    }
    missing_grammar = [g for g, present in grammar_present.items() if not present]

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

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    post_reserve_gib = free_gib - DISK_RESERVE_GIB

    print("--- grammar-aware bounded Construction topology v1.0.128 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"requests:                    {len(requests)}", flush=True)
    print(f"symbols:                     {len(symbols)}", flush=True)
    print(f"current chain contracts:     {len(chain):,}", flush=True)
    print("single-expiry pool:          nearest 1 actual expiry, DTE 7..90", flush=True)
    print("cross-expiry pool:           nearest 2 actual expiries, DTE 7..90", flush=True)
    print("strike envelope:             +/- 1.0x expected move + 1 nearest strike/right", flush=True)
    print(f"Construction grammar source: {engine_path}", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("execution filtering:         NOT RUN", flush=True)
    print("candidate materialization:   NOT RUN", flush=True)
    print(f"disk free GiB:               {free_gib:.2f}", flush=True)
    print(f"post-reserve GiB:            {post_reserve_gib:.2f}", flush=True)
    print(f"hard floor GiB:              {DISK_FLOOR_GIB:.2f}", flush=True)
    print()

    print("--- grammar source presence ---", flush=True)
    for g in EXPECTED_GRAMMAR:
        print(f"{g:<30} present={grammar_present[g]}", flush=True)
    print()

    grammar_counts = {g: [] for g in EXPECTED_GRAMMAR}
    total_per_request = []
    single_pool_counts = []
    cross_pool_counts = []
    zero_by_grammar = Counter()
    request_detail = []

    for idx, req in enumerate(requests, 1):
        sym = str(req["symbol"]).upper()
        horizon = int(req["horizon_days"])
        move = forecast_value(req, "expected_absolute_move")

        if not (0 <= move <= 1.0):
            raise RuntimeError(
                f"{req.get('request_id')}: invalid expected move {move}"
            )

        symbol_rows = by_symbol.get(sym, [])
        if not symbol_rows:
            raise RuntimeError(f"{sym}: missing current option chain")

        spot = infer_spot(symbol_rows)
        inv = expiry_inventory(symbol_rows, 90)
        if not inv:
            raise RuntimeError(f"{sym}: no DTE 7..90 expirations")

        one = nearest_expiries(inv, horizon, 1)
        two = nearest_expiries(inv, horizon, 2)

        if len(one) != 1:
            raise RuntimeError(f"{req.get('request_id')}: nearest-1 expiry missing")
        if len(two) < 2:
            raise RuntimeError(f"{req.get('request_id')}: nearest-2 expiries missing")

        single_rows = bounded_contracts(one, spot, move, 1)
        cross_rows = bounded_contracts(two, spot, move, 1)

        single_pool_counts.append(len(single_rows))
        cross_pool_counts.append(len(cross_rows))

        counts = {}
        for g in EXPECTED_GRAMMAR:
            c = grammar_count(g, single_rows, cross_rows, spot, move)
            counts[g] = c
            grammar_counts[g].append(c)
            if c == 0:
                zero_by_grammar[g] += 1

        total = sum(counts.values())
        total_per_request.append(total)

        request_detail.append({
            "request_id": req.get("request_id"),
            "symbol": sym,
            "horizon_days": horizon,
            "expected_absolute_move": move,
            "spot": spot,
            "single_expiry": {
                "expiration": one[0]["expiration"],
                "dte": one[0]["dte"],
                "contract_pool_count": len(single_rows),
            },
            "cross_expiries": [
                {
                    "expiration": x["expiration"],
                    "dte": x["dte"],
                }
                for x in two
            ],
            "cross_expiry_contract_pool_count": len(cross_rows),
            "grammar_candidate_counts": counts,
            "total_bounded_topology_candidates": total,
        })

        if idx <= 10 or idx % 100 == 0 or idx == len(requests):
            print(
                f"[TOPOLOGY {idx:3}/{len(requests)}] "
                f"{sym:<6} h={horizon:>2} "
                f"single={len(single_rows):>3} "
                f"cross={len(cross_rows):>3} "
                f"candidates={total:,}",
                flush=True,
            )

    grammar_summary = {}
    for g in EXPECTED_GRAMMAR:
        grammar_summary[g] = {
            "candidate_count_per_request": summarize(grammar_counts[g]),
            "zero_candidate_request_count": zero_by_grammar[g],
            "total_candidate_count": int(sum(grammar_counts[g])),
        }

    total_candidates = int(sum(total_per_request))
    # Conservative descriptor-only projection. Actual scored candidate rows will
    # be measured before materialization.
    projected_bytes_at_2k = total_candidates * 2048
    projected_gib_at_2k = projected_bytes_at_2k / (1024 ** 3)

    blockers = []
    warnings = []

    if missing_grammar:
        blockers.append(
            "expected_construction_grammar_missing_from_v1546:"
            + ",".join(missing_grammar)
        )

    if post_reserve_gib < DISK_FLOOR_GIB:
        blockers.append("disk_free_space_below_reserved_hard_floor")

    # Geometry availability is not required for every grammar on every request.
    # It is a property of listed strikes/expiries, not an eligibility decision.
    grammars_zero_everywhere = [
        g for g in EXPECTED_GRAMMAR
        if zero_by_grammar[g] == EXPECTED_REQUESTS
    ]
    if grammars_zero_everywhere:
        warnings.append(
            "grammars_with_zero_candidate_geometry_on_all_requests:"
            + ",".join(grammars_zero_everywhere)
        )

    # This stage does NOT authorize materialization merely because the projected
    # file would fit. First actual generator must be capped and validator-bound.
    materialization_authorized = False

    if blockers:
        decision = "GRAMMAR_AWARE_BOUNDED_TOPOLOGY_BLOCKED"
        next_gate = "RESOLVE_BOUNDED_TOPOLOGY_BLOCKERS"
    else:
        decision = "GRAMMAR_AWARE_BOUNDED_TOPOLOGY_PROVEN"
        next_gate = "VALIDATOR_BOUND_BOUNDED_CANDIDATE_GENERATOR_CANARY"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    detail_path = out_dir / "grammar_aware_bounded_topology_request_detail_v1128.jsonl"
    with detail_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in request_detail:
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")

    rules = {
        "artifact_type": "signalforge_bounded_construction_topology_rules",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "search_envelope": {
            "single_expiry_grammars": {
                "expiry_selection": "nearest_1_actual_expiry",
                "dte_min": 7,
                "dte_max": 90,
            },
            "cross_expiry_grammars": {
                "grammars": sorted(CROSS_EXPIRY),
                "expiry_selection": "nearest_2_actual_expiries",
                "dte_min": 7,
                "dte_max": 90,
            },
            "strike_corridor": "+/- 1.0x expected_absolute_move",
            "nearest_strike_floor_per_right_per_expiry": 1,
        },
        "geometry_bounds": {
            "vertical_max_strike_steps": VERTICAL_MAX_STRIKE_STEPS,
            "strangle_anchors_per_side": STRANGLE_ANCHORS_PER_SIDE,
            "iron_butterfly_centers": IRON_BUTTERFLY_CENTERS,
            "iron_butterfly_wings_per_side": IRON_BUTTERFLY_WINGS_PER_SIDE,
            "iron_condor_short_anchors_per_side": IRON_CONDOR_SHORT_ANCHORS_PER_SIDE,
            "iron_condor_wings_per_side": IRON_CONDOR_WINGS_PER_SIDE,
            "diagonal_max_cross_expiry_neighbors": DIAGONAL_MAX_CROSS_EXPIRY_NEIGHBORS,
        },
        "principles": {
            "all_supported_grammars_may_compete": True,
            "strategy_family_eligibility_used": False,
            "forecast_direction_used_as_family_gate": False,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
            "cross_expiry_pool_is_geometry_requirement_not_family_eligibility": True,
        },
    }
    rules_path = out_dir / "bounded_construction_topology_rules_v1128.json"
    rules_path.write_text(
        json.dumps(rules, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_grammar_aware_bounded_construction_topology",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "request_count": len(requests),
        "symbol_count": len(symbols),
        "construction_engine": str(engine_path),
        "grammar_count": len(EXPECTED_GRAMMAR),
        "grammar_presence": grammar_present,
        "single_expiry_pool_count": summarize(single_pool_counts),
        "cross_expiry_pool_count": summarize(cross_pool_counts),
        "total_bounded_topology_candidates_per_request": summarize(total_per_request),
        "total_bounded_topology_candidate_count": total_candidates,
        "projected_descriptor_gib_at_2k_per_candidate": projected_gib_at_2k,
        "grammar_summary": grammar_summary,
        "disk_free_gib": free_gib,
        "disk_reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": post_reserve_gib,
        "hard_floor_gib": DISK_FLOOR_GIB,
        "candidate_materialization_authorized": materialization_authorized,
        "is_ready": not blockers,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "strategy_family_eligibility_used": False,
            "all_supported_grammars_compete": True,
            "construction_engine_validators_not_yet_invoked": True,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
            "candidate_materialization_run": False,
            "full_cartesian_enumeration_authorized": False,
        },
        "next_gate": next_gate,
        "rules": str(rules_path),
        "detail_rows": str(detail_path),
    }

    summary_path = out_dir / "grammar_aware_bounded_topology_summary_v1128.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- bounded pool compact ---", flush=True)
    print(f"single-expiry contracts/request: {summary['single_expiry_pool_count']}", flush=True)
    print(f"cross-expiry contracts/request:  {summary['cross_expiry_pool_count']}", flush=True)
    print(f"topology candidates/request:     {summary['total_bounded_topology_candidates_per_request']}", flush=True)
    print(f"total topology candidates:       {total_candidates:,}", flush=True)
    print(f"2 KiB projection GiB:            {projected_gib_at_2k:.3f}", flush=True)
    print()

    print("--- grammar candidate compact ---", flush=True)
    for g in EXPECTED_GRAMMAR:
        rec = grammar_summary[g]
        stats = rec["candidate_count_per_request"]
        print(
            f"{g:<30} "
            f"median={stats['median']:.1f} "
            f"p95={stats['p95']:.1f} "
            f"max={stats['max']:.0f} "
            f"zero={rec['zero_candidate_request_count']} "
            f"total={rec['total_candidate_count']:,}",
            flush=True,
        )

    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {not blockers}", flush=True)
    print(f"decision:                     {decision}", flush=True)
    print(f"warning_count:                {len(warnings)}", flush=True)
    for w in warnings:
        print(f"  WARNING: {w}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"candidate materialization:    {materialization_authorized}", flush=True)
    print(f"next_gate:                     {next_gate}", flush=True)
    print(f"rules:                         {rules_path}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)
    print(f"detail:                        {detail_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Grammar-aware bounded Construction topology blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
