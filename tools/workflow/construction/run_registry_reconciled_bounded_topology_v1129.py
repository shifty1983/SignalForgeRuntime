from __future__ import annotations

import argparse
import dataclasses
import importlib
import json
import math
import shutil
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.129"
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

OUT_DIR_REL = Path(
    "artifacts/current_run/04_registry_reconciled_bounded_topology_v1129"
)

EXPECTED_REQUESTS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_REGISTRY_COUNT = 20

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

# Provenance-only mapping. These are NOT new registry families and are NOT gates.
LEGACY_ALIAS_MAP = {
    "call_credit_spread": ["bear_call_credit_spread"],
    "put_credit_spread": ["bull_put_credit_spread"],
    "calendar_spread": ["call_calendar", "put_calendar"],
    "call_calendar_spread": ["call_calendar"],
    "put_calendar_spread": ["put_calendar"],
    "diagonal_spread": ["call_diagonal", "put_diagonal"],
    "call_diagonal_spread": ["call_diagonal"],
    "put_diagonal_spread": ["put_diagonal"],
}

UNSUPPORTED_OLD_TOPOLOGY_NAMES = (
    "bear_call_debit_spread",
    "bull_put_debit_spread",
)

# Bounded topology rules. These are geometry-search limits only.
VERTICAL_MAX_STRIKE_STEPS = 3
STRANGLE_ANCHORS_PER_SIDE = 3
IRON_BUTTERFLY_CENTERS = 3
IRON_BUTTERFLY_WINGS_PER_SIDE = 2
IRON_CONDOR_SHORT_ANCHORS_PER_SIDE = 3
IRON_CONDOR_WINGS_PER_SIDE = 2
DIAGONAL_MAX_CROSS_EXPIRY_NEIGHBORS = 3
BUTTERFLY_CENTERS = 3
BUTTERFLY_WINGS_PER_SIDE = 2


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


def forecast_value(req: dict[str, Any], field: str) -> float:
    fc = req.get("forecast")
    if not isinstance(fc, dict):
        raise RuntimeError(f"{req.get('request_id')}: missing forecast")
    v = finite(fc.get(field))
    if v is None:
        raise RuntimeError(f"{req.get('request_id')}: missing numeric {field}")
    return v


def infer_spot(rows: list[dict[str, Any]]) -> float:
    vals = [finite(r.get("underlying_price")) for r in rows]
    vals = [v for v in vals if v is not None and v > 0]
    if not vals:
        raise RuntimeError("missing underlying price")
    return statistics.median(vals)


def expiry_inventory(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_exp = defaultdict(list)
    for r in rows:
        dte = r.get("dte")
        exp = r.get("expiration")
        if not isinstance(dte, int) or not exp:
            continue
        if 7 <= dte <= 90:
            by_exp[(str(exp), dte)].append(r)
    out = [
        {"expiration": exp, "dte": dte, "contracts": contracts}
        for (exp, dte), contracts in by_exp.items()
    ]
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
) -> list[dict[str, Any]]:
    width = max(0.01, expected_move)
    lo = spot * max(0.0, 1.0 - width)
    hi = spot * (1.0 + width)

    out = []
    seen = set()

    for exp in expiries:
        contracts = exp["contracts"]

        for r in contracts:
            strike = finite(r.get("strike"))
            if strike is None:
                continue
            if lo <= strike <= hi:
                cid = r.get("contract_id")
                if cid not in seen:
                    seen.add(cid)
                    out.append(r)

        # nearest-strike robustness floor: one per right/expiry
        for right in ("call", "put"):
            rr = [
                r for r in contracts
                if r.get("right") == right and finite(r.get("strike")) is not None
            ]
            rr.sort(
                key=lambda r: (
                    abs(float(r["strike"]) - spot),
                    float(r["strike"]),
                )
            )
            if rr:
                r = rr[0]
                cid = r.get("contract_id")
                if cid not in seen:
                    seen.add(cid)
                    out.append(r)

    return out


def group_exp_right(rows: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    out = defaultdict(list)
    for r in rows:
        exp = str(r.get("expiration") or "")
        right = str(r.get("right") or "")
        strike = finite(r.get("strike"))
        if exp and right in {"call", "put"} and strike is not None:
            out[(exp, right)].append(r)
    for key in out:
        out[key].sort(key=lambda r: float(r["strike"]))
    return out


def single_count(rows: list[dict[str, Any]], right: str) -> int:
    return sum(1 for r in rows if r.get("right") == right)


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
    expiries = sorted({exp for exp, _ in groups})
    total = 0
    for exp in expiries:
        calls = {float(r["strike"]) for r in groups.get((exp, "call"), [])}
        puts = {float(r["strike"]) for r in groups.get((exp, "put"), [])}
        total += len(calls & puts)
    return total


def strangle_count(rows: list[dict[str, Any]], spot: float, move: float) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({exp for exp, _ in groups})
    lower = spot * (1.0 - move)
    upper = spot * (1.0 + move)
    total = 0
    for exp in expiries:
        puts = [r for r in groups.get((exp, "put"), []) if float(r["strike"]) < spot]
        calls = [r for r in groups.get((exp, "call"), []) if float(r["strike"]) > spot]
        puts.sort(key=lambda r: abs(float(r["strike"]) - lower))
        calls.sort(key=lambda r: abs(float(r["strike"]) - upper))
        total += (
            len(puts[:STRANGLE_ANCHORS_PER_SIDE])
            * len(calls[:STRANGLE_ANCHORS_PER_SIDE])
        )
    return total


def calendar_count(rows: list[dict[str, Any]], right: str) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({exp for exp, rr in groups if rr == right})
    if len(expiries) < 2:
        return 0
    total = 0
    for i in range(len(expiries) - 1):
        for j in range(i + 1, len(expiries)):
            s1 = {float(r["strike"]) for r in groups.get((expiries[i], right), [])}
            s2 = {float(r["strike"]) for r in groups.get((expiries[j], right), [])}
            total += len(s1 & s2)
    return total


def diagonal_count(rows: list[dict[str, Any]], right: str) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({exp for exp, rr in groups if rr == right})
    if len(expiries) < 2:
        return 0
    total = 0
    for i in range(len(expiries) - 1):
        for j in range(i + 1, len(expiries)):
            near = groups.get((expiries[i], right), [])
            far = groups.get((expiries[j], right), [])
            if not near or not far:
                continue
            for nr in near:
                nk = float(nr["strike"])
                ranked = sorted(
                    far,
                    key=lambda r: (
                        abs(float(r["strike"]) - nk),
                        float(r["strike"]),
                    ),
                )
                total += min(DIAGONAL_MAX_CROSS_EXPIRY_NEIGHBORS, len(ranked))
    return total


def butterfly_count(rows: list[dict[str, Any]], right: str, spot: float) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({exp for exp, rr in groups if rr == right})
    total = 0

    for exp in expiries:
        contracts = groups.get((exp, right), [])
        strikes = sorted({float(r["strike"]) for r in contracts})
        centers = sorted(strikes, key=lambda s: abs(s - spot))[:BUTTERFLY_CENTERS]
        for center in centers:
            lower = sorted([s for s in strikes if s < center], reverse=True)[
                :BUTTERFLY_WINGS_PER_SIDE
            ]
            upper = sorted([s for s in strikes if s > center])[
                :BUTTERFLY_WINGS_PER_SIDE
            ]
            total += len(lower) * len(upper)
    return total


def iron_butterfly_count(rows: list[dict[str, Any]], spot: float) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({exp for exp, _ in groups})
    total = 0

    for exp in expiries:
        calls = {float(r["strike"]) for r in groups.get((exp, "call"), [])}
        puts = {float(r["strike"]) for r in groups.get((exp, "put"), [])}
        centers = sorted(calls & puts, key=lambda s: abs(s - spot))[
            :IRON_BUTTERFLY_CENTERS
        ]

        put_strikes = sorted(puts)
        call_strikes = sorted(calls)

        for center in centers:
            lower = sorted([s for s in put_strikes if s < center], reverse=True)[
                :IRON_BUTTERFLY_WINGS_PER_SIDE
            ]
            upper = sorted([s for s in call_strikes if s > center])[
                :IRON_BUTTERFLY_WINGS_PER_SIDE
            ]
            total += len(lower) * len(upper)

    return total


def iron_condor_count(rows: list[dict[str, Any]], spot: float, move: float) -> int:
    groups = group_exp_right(rows)
    expiries = sorted({exp for exp, _ in groups})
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
            put_wings = sorted(
                [r for r in puts if float(r["strike"]) < spk],
                key=lambda r: spk - float(r["strike"]),
            )[:IRON_CONDOR_WINGS_PER_SIDE]

            for sc in short_calls:
                sck = float(sc["strike"])
                if spk >= sck:
                    continue
                call_wings = sorted(
                    [r for r in calls if float(r["strike"]) > sck],
                    key=lambda r: float(r["strike"]) - sck,
                )[:IRON_CONDOR_WINGS_PER_SIDE]

                total += len(put_wings) * len(call_wings)

    return total


def registry_record(family_id: str, definition: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(definition):
        raw = dataclasses.asdict(definition)
    else:
        raw = {
            k: v
            for k, v in vars(definition).items()
            if not k.startswith("_")
        }

    chars = raw.get("characteristics") or {}
    return {
        "family_id": family_id,
        "generator_id": raw.get("generator_id", getattr(definition, "generator_id", None)),
        "characteristics": chars,
        "definition_repr": repr(definition),
    }


def load_registry(repo: Path) -> tuple[Any, dict[str, Any], list[str]]:
    src = repo / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))

    mod = importlib.import_module(
        "signalforge.engines.construction.streaming_construction_v1546"
    )
    engine = mod.StreamingRuleCompliantConstructionEngine()
    registry = dict(engine._registry)

    order = list(
        engine.family_execution_order(
            allowed_family_ids=tuple(registry.keys())
        )
    )
    return mod, registry, order


def generator_count(
    generator_id: str,
    single_rows: list[dict[str, Any]],
    cross_rows: list[dict[str, Any]],
    spot: float,
    move: float,
) -> int:
    dispatch = {
        "single_long_call": lambda: single_count(single_rows, "call"),
        "single_long_put": lambda: single_count(single_rows, "put"),
        "single_short_call": lambda: single_count(single_rows, "call"),
        "single_short_put": lambda: single_count(single_rows, "put"),
        "call_vertical_short_low_long_high": lambda: vertical_count(single_rows, "call"),
        "call_vertical_long_low_short_high": lambda: vertical_count(single_rows, "call"),
        "put_vertical_short_low_long_high": lambda: vertical_count(single_rows, "put"),
        "put_vertical_long_low_short_high": lambda: vertical_count(single_rows, "put"),
        "same_expiry_same_strike_long_call_put": lambda: straddle_count(single_rows),
        "same_expiry_same_strike_short_call_put": lambda: straddle_count(single_rows),
        "same_expiry_long_put_low_long_call_high": lambda: strangle_count(single_rows, spot, move),
        "same_expiry_short_put_low_short_call_high": lambda: strangle_count(single_rows, spot, move),
        "same_strike_short_near_long_far_call": lambda: calendar_count(cross_rows, "call"),
        "same_strike_short_near_long_far_put": lambda: calendar_count(cross_rows, "put"),
        "different_strike_short_near_long_far_call": lambda: diagonal_count(cross_rows, "call"),
        "different_strike_short_near_long_far_put": lambda: diagonal_count(cross_rows, "put"),
        "same_expiry_call_butterfly_1_2_1": lambda: butterfly_count(single_rows, "call", spot),
        "same_expiry_put_butterfly_1_2_1": lambda: butterfly_count(single_rows, "put", spot),
        "same_expiry_short_straddle_long_wings": lambda: iron_butterfly_count(single_rows, spot),
        "same_expiry_put_credit_plus_call_credit": lambda: iron_condor_count(single_rows, spot, move),
    }
    if generator_id not in dispatch:
        raise RuntimeError(f"unclassified registry generator_id: {generator_id}")
    return int(dispatch[generator_id]())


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

    for p in (
        req_rows_path, req_summary_path,
        chain_rows_path, chain_summary_path,
        adaptive_summary_path,
    ):
        if not p.is_file():
            raise RuntimeError(f"missing required input: {p}")

    req_summary = read_json(req_summary_path)
    chain_summary = read_json(chain_summary_path)
    adaptive_summary = read_json(adaptive_summary_path)

    if req_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.125 request surface not ready")
    if chain_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.120 current chain not ready")
    if adaptive_summary.get("decision") != "ADAPTIVE_SEARCH_ENVELOPE_FULL_COVERAGE_PROVEN":
        raise RuntimeError("v1.0.127 adaptive envelope not accepted")

    mod, registry, execution_order = load_registry(repo)

    if len(registry) != EXPECTED_REGISTRY_COUNT:
        raise RuntimeError(
            f"Construction registry count {len(registry)} != {EXPECTED_REGISTRY_COUNT}"
        )
    if set(execution_order) != set(registry):
        raise RuntimeError("execution order does not cover registry exactly")

    registry_records = [
        registry_record(fid, registry[fid])
        for fid in execution_order
    ]

    generator_ids = [r["generator_id"] for r in registry_records]
    if any(g is None for g in generator_ids):
        raise RuntimeError("registry family without generator_id")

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

    print("--- registry-reconciled bounded Construction topology v1.0.129 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"requests:                    {len(requests)}", flush=True)
    print(f"symbols:                     {len(symbols)}", flush=True)
    print(f"current contracts:           {len(chain):,}", flush=True)
    print(f"registry families:           {len(registry)}", flush=True)
    print("registry source:             live v1.5.46 family_registry()", flush=True)
    print("single-expiry pool:          nearest 1 actual expiry, DTE 7..90", flush=True)
    print("cross-expiry pool:           nearest 2 actual expiries, DTE 7..90", flush=True)
    print("strike envelope:             +/- 1.0x expected move + nearest strike/right", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("candidate materialization:   NOT RUN", flush=True)
    print(f"disk free GiB:               {free_gib:.2f}", flush=True)
    print(f"post-reserve GiB:            {post_reserve_gib:.2f}", flush=True)
    print(f"hard floor GiB:              {DISK_FLOOR_GIB:.2f}", flush=True)
    print()

    print("--- exact Construction registry execution order ---", flush=True)
    for rec in registry_records:
        chars = rec["characteristics"]
        print(
            f"{rec['family_id']:<24} "
            f"generator={rec['generator_id']} "
            f"legs={chars.get('leg_count')} "
            f"same_expiry={chars.get('same_expiration_required')} "
            f"same_strike={chars.get('same_strike_required')}",
            flush=True,
        )
    print()

    print("--- legacy alias reconciliation (provenance only) ---", flush=True)
    for alias, targets in LEGACY_ALIAS_MAP.items():
        missing = [t for t in targets if t not in registry]
        print(
            f"{alias:<28} -> {targets} "
            f"targets_present={not missing}",
            flush=True,
        )
    for name in UNSUPPORTED_OLD_TOPOLOGY_NAMES:
        print(
            f"{name:<28} -> NO CURRENT REGISTRY FAMILY "
            f"(excluded from corrected topology)",
            flush=True,
        )
    print()

    family_counts = {fid: [] for fid in execution_order}
    zero_counts = Counter()
    single_pool_counts = []
    cross_pool_counts = []
    total_per_request = []
    detail_rows = []

    for idx, req in enumerate(requests, 1):
        sym = str(req["symbol"]).upper()
        horizon = int(req["horizon_days"])
        move = forecast_value(req, "expected_absolute_move")

        if not (0 <= move <= 1.0):
            raise RuntimeError(f"{req.get('request_id')}: invalid move {move}")

        symbol_rows = by_symbol.get(sym, [])
        if not symbol_rows:
            raise RuntimeError(f"{sym}: missing chain")

        spot = infer_spot(symbol_rows)
        inv = expiry_inventory(symbol_rows)
        if not inv:
            raise RuntimeError(f"{sym}: no 7..90 DTE expiries")

        one = nearest_expiries(inv, horizon, 1)
        two = nearest_expiries(inv, horizon, 2)

        if len(one) != 1:
            raise RuntimeError(f"{req.get('request_id')}: missing nearest expiry")
        if len(two) < 2:
            raise RuntimeError(f"{req.get('request_id')}: missing second expiry")

        single_rows = bounded_contracts(one, spot, move)
        cross_rows = bounded_contracts(two, spot, move)

        single_pool_counts.append(len(single_rows))
        cross_pool_counts.append(len(cross_rows))

        counts = {}
        for rec in registry_records:
            fid = rec["family_id"]
            gid = rec["generator_id"]
            c = generator_count(gid, single_rows, cross_rows, spot, move)
            counts[fid] = c
            family_counts[fid].append(c)
            if c == 0:
                zero_counts[fid] += 1

        total = sum(counts.values())
        total_per_request.append(total)

        detail_rows.append({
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
            "registry_family_candidate_counts": counts,
            "total_registry_topology_candidates": total,
        })

        if idx <= 10 or idx % 100 == 0 or idx == len(requests):
            print(
                f"[REGISTRY {idx:3}/{len(requests)}] "
                f"{sym:<6} h={horizon:>2} "
                f"single={len(single_rows):>3} "
                f"cross={len(cross_rows):>3} "
                f"candidates={total:,}",
                flush=True,
            )

    family_summary = {}
    for fid in execution_order:
        family_summary[fid] = {
            "generator_id": next(
                r["generator_id"] for r in registry_records if r["family_id"] == fid
            ),
            "candidate_count_per_request": summarize(family_counts[fid]),
            "zero_candidate_request_count": zero_counts[fid],
            "total_candidate_count": int(sum(family_counts[fid])),
        }

    total_candidates = int(sum(total_per_request))
    projected_gib_at_2k = total_candidates * 2048 / (1024 ** 3)

    blockers = []
    warnings = []

    if post_reserve_gib < DISK_FLOOR_GIB:
        blockers.append("disk_free_space_below_reserved_hard_floor")

    unsupported_generators = [
        gid for gid in generator_ids
        if gid not in {
            "single_long_call",
            "single_long_put",
            "single_short_call",
            "single_short_put",
            "call_vertical_short_low_long_high",
            "call_vertical_long_low_short_high",
            "put_vertical_short_low_long_high",
            "put_vertical_long_low_short_high",
            "same_expiry_same_strike_long_call_put",
            "same_expiry_same_strike_short_call_put",
            "same_expiry_long_put_low_long_call_high",
            "same_expiry_short_put_low_short_call_high",
            "same_strike_short_near_long_far_call",
            "same_strike_short_near_long_far_put",
            "different_strike_short_near_long_far_call",
            "different_strike_short_near_long_far_put",
            "same_expiry_call_butterfly_1_2_1",
            "same_expiry_put_butterfly_1_2_1",
            "same_expiry_short_straddle_long_wings",
            "same_expiry_put_credit_plus_call_credit",
        }
    ]
    if unsupported_generators:
        blockers.append(
            "unclassified_registry_generators:" + ",".join(sorted(set(unsupported_generators)))
        )

    zero_everywhere = [
        fid for fid in execution_order
        if zero_counts[fid] == EXPECTED_REQUESTS
    ]
    if zero_everywhere:
        warnings.append(
            "registry_families_zero_geometry_everywhere:" + ",".join(zero_everywhere)
        )

    decision = (
        "REGISTRY_RECONCILED_BOUNDED_TOPOLOGY_PROVEN"
        if not blockers
        else "REGISTRY_RECONCILED_BOUNDED_TOPOLOGY_BLOCKED"
    )
    next_gate = (
        "VALIDATOR_BOUND_BOUNDED_CANDIDATE_GENERATOR_CANARY"
        if not blockers
        else "RESOLVE_REGISTRY_RECONCILIATION_BLOCKERS"
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    detail_path = out_dir / "registry_reconciled_topology_request_detail_v1129.jsonl"
    with detail_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in detail_rows:
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")

    registry_path = out_dir / "construction_registry_contract_v1129.json"
    registry_path.write_text(
        json.dumps({
            "artifact_type": "signalforge_construction_registry_contract",
            "runtime_version": VERSION,
            "decision_date": DAY,
            "engine_id": getattr(mod, "ENGINE_ID", None),
            "engine_version": getattr(mod, "ENGINE_VERSION", None),
            "registry_count": len(registry),
            "execution_order": execution_order,
            "families": registry_records,
            "legacy_alias_map": LEGACY_ALIAS_MAP,
            "unsupported_old_topology_names": list(UNSUPPORTED_OLD_TOPOLOGY_NAMES),
            "strategy_family_eligibility_used": False,
        }, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_registry_reconciled_bounded_construction_topology",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "request_count": len(requests),
        "symbol_count": len(symbols),
        "registry_family_count": len(registry),
        "registry_execution_order": execution_order,
        "registry_contract": str(registry_path),
        "single_expiry_pool_count": summarize(single_pool_counts),
        "cross_expiry_pool_count": summarize(cross_pool_counts),
        "registry_topology_candidates_per_request": summarize(total_per_request),
        "total_registry_topology_candidate_count": total_candidates,
        "projected_descriptor_gib_at_2k_per_candidate": projected_gib_at_2k,
        "family_summary": family_summary,
        "legacy_alias_map": LEGACY_ALIAS_MAP,
        "unsupported_old_topology_names": list(UNSUPPORTED_OLD_TOPOLOGY_NAMES),
        "disk_free_gib": free_gib,
        "disk_reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": post_reserve_gib,
        "hard_floor_gib": DISK_FLOOR_GIB,
        "candidate_materialization_authorized": False,
        "is_ready": not blockers,
        "decision": decision,
        "warnings": warnings,
        "warning_count": len(warnings),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "live_registry_is_grammar_authority": True,
            "legacy_aliases_are_not_independent_families": True,
            "unsupported_old_topology_names_not_invented": True,
            "all_20_registered_families_included": True,
            "strategy_family_eligibility_used": False,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
            "candidate_materialization_run": False,
            "full_cartesian_enumeration_authorized": False,
        },
        "next_gate": next_gate,
        "detail_rows": str(detail_path),
    }

    summary_path = out_dir / "registry_reconciled_bounded_topology_summary_v1129.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- corrected bounded pool compact ---", flush=True)
    print(f"single-expiry contracts/request: {summary['single_expiry_pool_count']}", flush=True)
    print(f"cross-expiry contracts/request:  {summary['cross_expiry_pool_count']}", flush=True)
    print(f"registry candidates/request:     {summary['registry_topology_candidates_per_request']}", flush=True)
    print(f"total registry candidates:       {total_candidates:,}", flush=True)
    print(f"2 KiB projection GiB:            {projected_gib_at_2k:.3f}", flush=True)
    print()

    print("--- concrete registry-family candidate compact ---", flush=True)
    for fid in execution_order:
        rec = family_summary[fid]
        stats = rec["candidate_count_per_request"]
        print(
            f"{fid:<24} "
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
    print(f"registry_family_count:         {len(registry)}", flush=True)
    print(f"warning_count:                 {len(warnings)}", flush=True)
    for w in warnings:
        print(f"  WARNING: {w}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print("candidate materialization:    False", flush=True)
    print(f"next_gate:                     {next_gate}", flush=True)
    print(f"registry:                      {registry_path}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)
    print(f"detail:                        {detail_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Registry-reconciled bounded Construction topology blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
