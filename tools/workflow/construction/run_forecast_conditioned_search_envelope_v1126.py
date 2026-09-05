from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.126"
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

OUT_DIR_REL = Path(
    "artifacts/current_run/04_construction_search_envelope_v1126"
)

DTE_POLICIES = {
    "tight": lambda h: (
        max(7, math.floor(0.75 * h)),
        min(90, math.ceil(1.25 * h)),
    ),
    "balanced": lambda h: (
        max(7, math.floor(0.50 * h)),
        min(90, math.ceil(1.50 * h)),
    ),
    "broad": lambda h: (
        7,
        min(90, max(14, math.ceil(2.00 * h))),
    ),
}

MOVE_MULTIPLIERS = (1.0, 1.5, 2.0)

EXPECTED_REQUESTS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = {5, 10, 20, 40, 60}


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


def summarize(vals: list[float | int]) -> dict[str, Any]:
    if not vals:
        return {
            "count": 0, "min": None, "p25": None, "median": None,
            "p75": None, "p90": None, "p95": None,
            "max": None, "mean": None,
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


def n_choose_k(n: int, k: int) -> int:
    if n < k or k < 0:
        return 0
    if k == 0:
        return 1
    k = min(k, n - k)
    out = 1
    for i in range(1, k + 1):
        out = out * (n - k + i) // i
    return out


def infer_spot(rows: list[dict[str, Any]]) -> float | None:
    vals = [
        finite(r.get("underlying_price"))
        for r in rows
    ]
    vals = [x for x in vals if x is not None and x > 0]
    return statistics.median(vals) if vals else None


def forecast_value(req: dict[str, Any], field: str) -> float | None:
    fc = req.get("forecast")
    if not isinstance(fc, dict):
        return None
    return finite(fc.get(field))


def validate_move_scale(move: float | None) -> tuple[float | None, str]:
    if move is None:
        return None, "missing"
    if 0 <= move <= 1.0:
        return move, "fraction"
    return None, "out_of_expected_fraction_range"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    req_rows_path = repo / REQ_ROWS_REL
    req_summary_path = repo / REQ_SUMMARY_REL
    chain_rows_path = repo / CHAIN_ROWS_REL
    chain_summary_path = repo / CHAIN_SUMMARY_REL

    for p in (
        req_rows_path,
        req_summary_path,
        chain_rows_path,
        chain_summary_path,
    ):
        if not p.is_file():
            raise RuntimeError(f"missing required input: {p}")

    req_summary = read_json(req_summary_path)
    chain_summary = read_json(chain_summary_path)

    if req_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.125 Structure Search Request is not ready")
    if chain_summary.get("is_ready") is not True:
        raise RuntimeError("v1.0.120 current option chain is not ready")
    if str(req_summary.get("decision_date"))[:10] != DAY:
        raise RuntimeError("request decision date mismatch")
    if str(chain_summary.get("decision_date"))[:10] != DAY:
        raise RuntimeError("chain decision date mismatch")

    requests = [
        r for r in read_jsonl(req_rows_path)
        if str(r.get("decision_date") or "")[:10] == DAY
    ]
    chain = read_jsonl(chain_rows_path)

    symbols = sorted({
        str(r.get("symbol") or "").upper()
        for r in requests
        if r.get("symbol")
    })
    horizons = sorted({
        int(r["horizon_days"])
        for r in requests
        if r.get("horizon_days") is not None
    })

    if len(requests) != EXPECTED_REQUESTS:
        raise RuntimeError(f"request count {len(requests)} != {EXPECTED_REQUESTS}")
    if len(symbols) != EXPECTED_SYMBOLS:
        raise RuntimeError(f"symbol count {len(symbols)} != {EXPECTED_SYMBOLS}")
    if set(horizons) != EXPECTED_HORIZONS:
        raise RuntimeError(f"horizons {horizons} != {sorted(EXPECTED_HORIZONS)}")

    by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in chain:
        sym = str(
            row.get("symbol")
            or row.get("underlying_symbol")
            or ""
        ).upper()
        if sym:
            by_symbol[sym].append(row)

    missing_chain_symbols = [s for s in symbols if s not in by_symbol]
    if missing_chain_symbols:
        raise RuntimeError(
            f"{len(missing_chain_symbols)} request symbols missing from current chain"
        )

    spot_by_symbol = {
        sym: infer_spot(by_symbol[sym])
        for sym in symbols
    }
    missing_spot = [s for s, v in spot_by_symbol.items() if v is None]
    if missing_spot:
        raise RuntimeError(
            f"{len(missing_spot)} symbols have no underlying price"
        )

    envelope_counts = defaultdict(list)
    envelope_calls = defaultdict(list)
    envelope_puts = defaultdict(list)
    envelope_expirations = defaultdict(list)
    envelope_pair_combos = defaultdict(list)
    envelope_four_leg_combos = defaultdict(list)

    move_status = Counter()
    moves = []
    expected_returns = []
    probabilities_up = []
    detail = []

    print("--- forecast-conditioned Construction search-envelope rerun v1.0.126 ---", flush=True)
    print(f"decision date:               {DAY}", flush=True)
    print(f"requests:                    {len(requests)}", flush=True)
    print(f"symbols:                     {len(symbols)}", flush=True)
    print(f"current contracts:           {len(chain):,}", flush=True)
    print("request source:              v1.0.125 Opportunity + frozen v1.4.8 Forecast", flush=True)
    print("Strategy Family Eligibility: NOT USED", flush=True)
    print("Construction grammar:        NOT INVOKED", flush=True)
    print("execution filtering:         NOT RUN", flush=True)
    print(flush=True)

    for idx, req in enumerate(requests, 1):
        sym = str(req["symbol"]).upper()
        h = int(req["horizon_days"])
        spot = spot_by_symbol[sym]

        raw_move = forecast_value(req, "expected_absolute_move")
        move, status = validate_move_scale(raw_move)
        move_status[status] += 1
        if move is not None:
            moves.append(move)

        er = forecast_value(req, "expected_return")
        if er is not None:
            expected_returns.append(er)

        pu = forecast_value(req, "probability_up")
        if pu is not None:
            probabilities_up.append(pu)

        rec = {
            "request_id": req["request_id"],
            "symbol": sym,
            "horizon_days": h,
            "spot": spot,
            "expected_absolute_move": raw_move,
            "expected_return": er,
            "probability_up": pu,
            "envelopes": {},
        }

        symbol_rows = by_symbol[sym]

        for policy_name, fn in DTE_POLICIES.items():
            dlo, dhi = fn(h)
            dte_rows = [
                r for r in symbol_rows
                if isinstance(r.get("dte"), int)
                and dlo <= r["dte"] <= dhi
            ]

            for mult in MOVE_MULTIPLIERS:
                label = f"{policy_name}_move_{mult:g}x"

                if move is None:
                    selected = []
                    strike_lo = None
                    strike_hi = None
                else:
                    width = max(0.01, move * mult)
                    strike_lo = spot * max(0.0, 1.0 - width)
                    strike_hi = spot * (1.0 + width)
                    selected = [
                        r for r in dte_rows
                        if finite(r.get("strike")) is not None
                        and strike_lo <= float(r["strike"]) <= strike_hi
                    ]

                n = len(selected)
                calls = sum(1 for r in selected if r.get("right") == "call")
                puts = sum(1 for r in selected if r.get("right") == "put")
                exps = len({
                    str(r.get("expiration"))
                    for r in selected
                    if r.get("expiration")
                })

                pairs = n_choose_k(n, 2)
                four_leg = n_choose_k(n, 4)

                envelope_counts[label].append(n)
                envelope_calls[label].append(calls)
                envelope_puts[label].append(puts)
                envelope_expirations[label].append(exps)
                envelope_pair_combos[label].append(pairs)
                envelope_four_leg_combos[label].append(four_leg)

                rec["envelopes"][label] = {
                    "dte_min": dlo,
                    "dte_max": dhi,
                    "strike_min": strike_lo,
                    "strike_max": strike_hi,
                    "contract_count": n,
                    "call_count": calls,
                    "put_count": puts,
                    "expiration_count": exps,
                    "blind_pair_combinations": pairs,
                    "blind_four_leg_combinations": four_leg,
                }

        detail.append(rec)

        if idx <= 10 or idx % 100 == 0 or idx == len(requests):
            print(
                f"[ENVELOPE {idx:3}/{len(requests)}] "
                f"{sym:<6} h={h:>2} move={raw_move}",
                flush=True,
            )

    envelope_summary = {}
    for label in sorted(envelope_counts):
        envelope_summary[label] = {
            "contract_count": summarize(envelope_counts[label]),
            "call_count": summarize(envelope_calls[label]),
            "put_count": summarize(envelope_puts[label]),
            "expiration_count": summarize(envelope_expirations[label]),
            "blind_pair_combinations": summarize(envelope_pair_combos[label]),
            "blind_four_leg_combinations": summarize(envelope_four_leg_combos[label]),
            "zero_contract_request_count": sum(
                1 for x in envelope_counts[label] if x == 0
            ),
            "requests_over_250_contracts": sum(
                1 for x in envelope_counts[label] if x > 250
            ),
            "requests_over_500_contracts": sum(
                1 for x in envelope_counts[label] if x > 500
            ),
            "requests_over_1000_contracts": sum(
                1 for x in envelope_counts[label] if x > 1000
            ),
        }

    viable = []
    for label, rec in envelope_summary.items():
        if rec["zero_contract_request_count"] == 0:
            viable.append((
                rec["contract_count"]["median"],
                rec["contract_count"]["p95"],
                rec["contract_count"]["max"],
                label,
            ))
    viable.sort()
    advisory = viable[0][3] if viable else None

    blockers = []
    if move_status.get("missing", 0):
        blockers.append("expected_absolute_move_missing")
    if move_status.get("out_of_expected_fraction_range", 0):
        blockers.append("expected_absolute_move_scale_requires_review")
    if len(expected_returns) != EXPECTED_REQUESTS:
        blockers.append("expected_return_not_full_coverage")
    if len(probabilities_up) != EXPECTED_REQUESTS:
        blockers.append("probability_up_not_full_coverage")
    if advisory is None:
        blockers.append("no_full_coverage_envelope")

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    detail_path = out_dir / "construction_search_envelope_request_detail_v1126.jsonl"
    with detail_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in detail:
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")

    summary = {
        "artifact_type": "signalforge_forecast_conditioned_construction_search_envelope",
        "runtime_version": VERSION,
        "created_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "decision_date": DAY,
        "request_count": len(requests),
        "symbol_count": len(symbols),
        "current_chain_contract_count": len(chain),
        "request_source": str(req_rows_path),
        "chain_source": str(chain_rows_path),
        "expected_move_status_counts": dict(move_status),
        "expected_absolute_move_stats": summarize(moves),
        "expected_return_stats": summarize(expected_returns),
        "probability_up_stats": summarize(probabilities_up),
        "dte_policies": {
            name: {
                str(h): {"min": fn(h)[0], "max": fn(h)[1]}
                for h in sorted(EXPECTED_HORIZONS)
            }
            for name, fn in DTE_POLICIES.items()
        },
        "move_multipliers": list(MOVE_MULTIPLIERS),
        "envelope_summary": envelope_summary,
        "advisory_smallest_full_coverage_envelope": advisory,
        "advisory_is_policy": False,
        "is_ready": not blockers,
        "decision": (
            "FORECAST_CONDITIONED_SEARCH_ENVELOPE_PROVEN"
            if not blockers
            else "FORECAST_CONDITIONED_SEARCH_ENVELOPE_BLOCKED"
        ),
        "blockers": blockers,
        "blocker_count": len(blockers),
        "policy": {
            "strategy_family_eligibility_used": False,
            "strategy_family_selected": False,
            "construction_grammar_invoked": False,
            "execution_filter_applied": False,
            "historical_expectancy_filter_applied": False,
            "expected_return_used_as_gate": False,
            "probability_up_used_as_gate": False,
            "diagnostic_only": True,
        },
        "next_gate": (
            "GRAMMAR_AWARE_BOUNDED_CONSTRUCTION_SEARCH_PROTOTYPE"
            if not blockers
            else "RESOLVE_FORECAST_CONDITIONED_ENVELOPE_BLOCKERS"
        ),
        "detail_rows": str(detail_path),
    }

    summary_path = out_dir / "construction_search_envelope_summary_v1126.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- forecast scale compact ---", flush=True)
    print(f"expected-move status:         {dict(move_status)}", flush=True)
    print(f"expected-move stats:          {summary['expected_absolute_move_stats']}", flush=True)
    print(f"expected-return stats:        {summary['expected_return_stats']}", flush=True)
    print(f"probability-up stats:         {summary['probability_up_stats']}", flush=True)
    print()
    print("--- envelope compact ---", flush=True)
    for label in sorted(envelope_summary):
        rec = envelope_summary[label]
        c = rec["contract_count"]
        print(
            f"{label:<24} "
            f"median={c['median']:.1f} "
            f"p95={c['p95']:.1f} "
            f"max={c['max']:.0f} "
            f"zero={rec['zero_contract_request_count']} "
            f">500={rec['requests_over_500_contracts']}",
            flush=True,
        )

    print()
    print("--- compact result ---", flush=True)
    print(f"is_ready:                     {not blockers}", flush=True)
    print(f"decision:                     {summary['decision']}", flush=True)
    print(f"advisory envelope:            {advisory}", flush=True)
    print(f"blocker_count:                 {len(blockers)}", flush=True)
    for b in blockers:
        print(f"  BLOCKER: {b}", flush=True)
    print(f"next_gate:                     {summary['next_gate']}", flush=True)
    print(f"summary:                       {summary_path}", flush=True)
    print(f"detail:                        {detail_path}", flush=True)

    if blockers:
        raise RuntimeError(
            "Forecast-conditioned search-envelope rerun blocked: "
            + ",".join(blockers)
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
