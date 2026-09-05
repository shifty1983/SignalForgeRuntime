
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import math
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

VERSION = "1.0.218"

INDEX_DB_REL = Path(
    "artifacts/expectancy_quote_history_index_v1534/"
    "signalforge_option_history_index_v1534.sqlite"
)
CANONICAL_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/signalforge_option_contract_execution_features_v21.jsonl"
)
CALENDAR_REL = Path(
    "artifacts/current_run/04_located_historical_quote_index_inspector_v1211/"
    "historical_option_observation_calendar_v1211.json"
)
V1217_SUMMARY_REL = Path(
    "artifacts/current_run/04_r5_recovered_320_key_trace_v1217/"
    "r5_recovered_320_key_trace_summary_v1217.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_surface_offset_coverage_canary_v1218"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_SAMPLE_DATES = 52
KNOWN_DATES = {
    "2021-06-01",
    "2025-12-15",
    "2026-06-15",
    "2026-07-10",
    "2026-07-15",
}

NEAR_TARGET_DTE = 30
FAR_TARGET_DTE = 60

ALIASES = {
    "quote_date": [
        "quote_date", "date", "as_of", "decision_date",
        "observation_date", "trade_date",
    ],
    "symbol": [
        "symbol", "ticker", "underlying_symbol", "underlying_ticker",
    ],
    "expiration": [
        "expiration", "expiry", "expiration_date", "expiry_date",
    ],
    "option_type": [
        "option_type", "right", "put_call", "call_put", "type",
    ],
    "strike": [
        "strike", "strike_price",
    ],
    "bid": [
        "bid", "bid_price",
    ],
    "ask": [
        "ask", "ask_price",
    ],
    "delta": [
        "delta", "option_delta",
    ],
    "iv": [
        "implied_volatility", "implied_vol", "iv",
        "mark_iv", "mid_iv",
    ],
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(v: Any) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        "_",
        str(v).strip().lower(),
    ).strip("_")


def finite(v: Any) -> float | None:
    try:
        x = float(v)
    except Exception:
        return None
    return x if math.isfinite(x) else None


def parse_date(v: Any) -> dt.date | None:
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    try:
        return dt.date.fromisoformat(s[:10])
    except Exception:
        return None


def normalize_type(v: Any) -> str | None:
    s = str(v).strip().lower() if v is not None else ""
    if s in {"c", "call", "calls"}:
        return "call"
    if s in {"p", "put", "puts"}:
        return "put"
    return None


def roughly_equal(a: Any, b: Any, tol: float = 1e-8) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    fa = finite(a)
    fb = finite(b)
    if fa is None or fb is None:
        return str(a).strip() == str(b).strip()
    return abs(fa - fb) <= tol


def bind_fields(obj: dict[str, Any]) -> dict[str, str | None]:
    by_norm = {}
    for key in obj:
        by_norm.setdefault(nk(key), key)

    out = {}
    for field, aliases in ALIASES.items():
        found = None
        for alias in aliases:
            hit = by_norm.get(nk(alias))
            if hit is not None:
                found = hit
                break
        out[field] = found
    return out


def get_bound(
    obj: dict[str, Any],
    bindings: dict[str, str | None],
    field: str,
) -> Any:
    key = bindings.get(field)
    return obj.get(key) if key else None


def sqlite_readonly(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def select_dates(calendar_dates: list[str]) -> list[str]:
    dates = sorted(set(calendar_dates))
    if not dates:
        return []

    chosen = set()
    n = len(dates)

    if TARGET_SAMPLE_DATES <= 1:
        chosen.add(dates[n // 2])
    else:
        for i in range(TARGET_SAMPLE_DATES):
            pos = round(i * (n - 1) / (TARGET_SAMPLE_DATES - 1))
            chosen.add(dates[pos])

    for day in KNOWN_DATES:
        if day in dates:
            chosen.add(day)

    return sorted(chosen)


def read_bound_source_row(
    fh,
    file_size: int,
    idx: dict[str, Any],
) -> dict[str, Any]:
    offset = int(idx["source_offset"])

    result = {
        "status": None,
        "offset": offset,
        "json_ok": False,
        "core_match": False,
        "quote_match": False,
        "delta": None,
        "iv": None,
    }

    if offset < 0 or offset >= file_size:
        result["status"] = "offset_out_of_range"
        return result

    fh.seek(offset)
    raw = fh.readline()

    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception:
        result["status"] = "json_decode_fail"
        return result

    if not isinstance(obj, dict):
        result["status"] = "json_not_object"
        return result

    result["json_ok"] = True
    bindings = bind_fields(obj)

    core_checks = [
        str(get_bound(obj, bindings, "quote_date"))[:10]
        == str(idx["quote_date"])[:10],
        str(get_bound(obj, bindings, "symbol")).upper().strip()
        == str(idx["symbol"]).upper().strip(),
        str(get_bound(obj, bindings, "expiration"))[:10]
        == str(idx["expiration"])[:10],
        normalize_type(get_bound(obj, bindings, "option_type"))
        == normalize_type(idx["option_type"]),
        roughly_equal(
            get_bound(obj, bindings, "strike"),
            idx["strike"],
        ),
    ]

    if not all(core_checks):
        result["status"] = "core_key_mismatch"
        return result

    result["core_match"] = True

    quote_match = (
        roughly_equal(get_bound(obj, bindings, "bid"), idx["bid"])
        and roughly_equal(get_bound(obj, bindings, "ask"), idx["ask"])
    )
    result["quote_match"] = quote_match

    delta = finite(get_bound(obj, bindings, "delta"))
    iv = finite(get_bound(obj, bindings, "iv"))
    result["delta"] = delta
    result["iv"] = iv

    if delta is None or iv is None:
        result["status"] = "surface_fields_missing"
        return result

    result["status"] = (
        "bound_exact_quote"
        if quote_match
        else "bound_core_quote_changed"
    )
    return result


def nearest_contract(
    rows: list[dict[str, Any]],
    option_type: str,
    target_delta: float,
) -> dict[str, Any] | None:
    candidates = [
        r for r in rows
        if r["option_type"] == option_type
        and r["delta"] is not None
        and r["iv"] is not None
        and r["iv"] >= 0
    ]

    if not candidates:
        return None

    return min(
        candidates,
        key=lambda r: (
            abs(r["delta"] - target_delta),
            abs(r["strike"]),
        ),
    )


def surface_for_symbol_date(
    quote_date: dt.date,
    symbol: str,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    by_expiry = collections.defaultdict(list)

    for row in rows:
        expiry = row["expiration"]
        if expiry is None or expiry <= quote_date:
            continue
        by_expiry[expiry].append(row)

    if not by_expiry:
        return {
            "quote_date": quote_date.isoformat(),
            "symbol": symbol,
            "surface_ready": False,
            "blocker": "no_positive_dte_expiries",
        }

    expiries = sorted(by_expiry)
    dtes = {e: (e - quote_date).days for e in expiries}

    near_expiry = min(
        expiries,
        key=lambda e: (
            abs(dtes[e] - NEAR_TARGET_DTE),
            dtes[e],
        ),
    )
    near_dte = dtes[near_expiry]
    near_rows = by_expiry[near_expiry]

    call50 = nearest_contract(near_rows, "call", +0.50)
    put50 = nearest_contract(near_rows, "put", -0.50)
    call25 = nearest_contract(near_rows, "call", +0.25)
    put25 = nearest_contract(near_rows, "put", -0.25)

    atm_vals = [
        r["iv"]
        for r in (call50, put50)
        if r is not None
    ]
    near_atm = (
        sum(atm_vals) / len(atm_vals)
        if atm_vals
        else None
    )

    skew = (
        put25["iv"] - call25["iv"]
        if put25 is not None and call25 is not None
        else None
    )

    far_candidates = [
        e for e in expiries
        if dtes[e] > near_dte
    ]
    far_expiry = (
        min(
            far_candidates,
            key=lambda e: (
                abs(dtes[e] - FAR_TARGET_DTE),
                dtes[e],
            ),
        )
        if far_candidates
        else None
    )

    far_dte = dtes[far_expiry] if far_expiry is not None else None
    far_atm = None

    if far_expiry is not None:
        far_rows = by_expiry[far_expiry]
        far_call50 = nearest_contract(far_rows, "call", +0.50)
        far_put50 = nearest_contract(far_rows, "put", -0.50)
        far_vals = [
            r["iv"]
            for r in (far_call50, far_put50)
            if r is not None
        ]
        if far_vals:
            far_atm = sum(far_vals) / len(far_vals)

    term_slope = None
    if (
        near_atm is not None
        and far_atm is not None
        and far_dte is not None
        and far_dte > near_dte
    ):
        term_slope = (
            far_atm - near_atm
        ) / (
            (far_dte - near_dte) / 365.0
        )

    blockers = []
    if near_atm is None:
        blockers.append("near_atm_missing")
    if skew is None:
        blockers.append("skew_missing")
    if far_expiry is None:
        blockers.append("far_expiry_missing")
    elif far_atm is None:
        blockers.append("far_atm_missing")
    if term_slope is None:
        blockers.append("term_slope_missing")

    return {
        "quote_date": quote_date.isoformat(),
        "symbol": symbol,
        "surface_ready": not blockers,
        "blocker": ";".join(blockers) if blockers else None,
        "atm_iv_30d": near_atm,
        "skew_25delta": skew,
        "atm_term_slope": term_slope,
        "near_expiration": near_expiry.isoformat(),
        "near_dte": near_dte,
        "near_dte_error": abs(near_dte - NEAR_TARGET_DTE),
        "far_expiration": (
            far_expiry.isoformat()
            if far_expiry is not None
            else None
        ),
        "far_dte": far_dte,
        "far_dte_error": (
            abs(far_dte - FAR_TARGET_DTE)
            if far_dte is not None
            else None
        ),
        "call25_delta_error": (
            abs(call25["delta"] - 0.25)
            if call25 is not None
            else None
        ),
        "put25_delta_error": (
            abs(put25["delta"] + 0.25)
            if put25 is not None
            else None
        ),
        "usable_contract_rows": len(rows),
    }


def percentile(values: list[float], q: float) -> float | None:
    vals = sorted(
        float(x) for x in values
        if x is not None and math.isfinite(float(x))
    )
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    pos = (len(vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return vals[lo]
    frac = pos - lo
    return vals[lo] * (1 - frac) + vals[hi] * frac


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "db": repo / INDEX_DB_REL,
        "canonical": repo / CANONICAL_REL,
        "calendar": repo / CALENDAR_REL,
        "v1217_summary": repo / V1217_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1217 = read_json(required["v1217_summary"])
    if s1217.get("decision") != "R5_RECOVERED_320_KEY_TRACE_BLOCKED":
        raise RuntimeError("v1.0.217 is not in expected blocked state")

    calendar = read_json(required["calendar"])
    calendar_dates = calendar.get("dates") or []
    sample_dates = select_dates(calendar_dates)

    if len(sample_dates) < 50:
        raise RuntimeError(
            f"insufficient stratified sample dates: {len(sample_dates)}"
        )

    print("--- historical surface offset coverage canary v1.0.218 ---")
    print(f"calendar dates:               {len(calendar_dates)}")
    print(f"sample dates:                 {len(sample_dates)}")
    print(f"first sample:                 {sample_dates[0]}")
    print(f"last sample:                  {sample_dates[-1]}")
    print(f"known July 10 included:       {'2026-07-10' in sample_dates}")
    print("missing R5 recovery lineage:  NON-BLOCKING FOR CANARY")
    print("canonical full scan:          NO")
    print("SQLite rows:                  SAMPLE DATES ONLY")
    print("surface use rule:             CORE KEY + DELTA + IV")
    print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    status_counts = collections.Counter()
    date_stats = {}
    blocker_counts = collections.Counter()

    surface_rows = []
    total_index_rows = 0
    usable_source_rows = 0
    exact_quote_rows = 0
    quote_changed_rows = 0

    near_dte_errors = []
    far_dte_errors = []
    call25_errors = []
    put25_errors = []

    conn = sqlite_readonly(required["db"])
    canonical_size = required["canonical"].stat().st_size

    try:
        with required["canonical"].open("rb") as fh:
            for i, day in enumerate(sample_dates, 1):
                rows = conn.execute(
                    """
                    SELECT quote_date, symbol, expiration, option_type,
                           strike, bid, ask, underlying, source_offset
                    FROM quotes
                    WHERE quote_date = ?
                    ORDER BY symbol, expiration, strike, option_type
                    """,
                    (day,),
                ).fetchall()

                grouped = collections.defaultdict(list)
                day_status = collections.Counter()

                for sql_row in rows:
                    idx = dict(sql_row)
                    total_index_rows += 1

                    bound = read_bound_source_row(
                        fh,
                        canonical_size,
                        idx,
                    )
                    status_counts[bound["status"]] += 1
                    day_status[bound["status"]] += 1

                    if bound["status"] not in {
                        "bound_exact_quote",
                        "bound_core_quote_changed",
                    }:
                        continue

                    usable_source_rows += 1
                    if bound["status"] == "bound_exact_quote":
                        exact_quote_rows += 1
                    else:
                        quote_changed_rows += 1

                    exp = parse_date(idx["expiration"])
                    opt_type = normalize_type(idx["option_type"])

                    if exp is None or opt_type is None:
                        continue

                    grouped[str(idx["symbol"]).upper().strip()].append({
                        "expiration": exp,
                        "option_type": opt_type,
                        "strike": float(idx["strike"]),
                        "delta": bound["delta"],
                        "iv": bound["iv"],
                    })

                qd = parse_date(day)
                ready_count = 0
                symbol_count = len(grouped)

                for symbol, contracts in grouped.items():
                    surface = surface_for_symbol_date(
                        qd,
                        symbol,
                        contracts,
                    )
                    surface_rows.append(surface)

                    if surface["surface_ready"]:
                        ready_count += 1
                    else:
                        blocker_counts[
                            surface.get("blocker") or "unknown"
                        ] += 1

                    for key, target in (
                        ("near_dte_error", near_dte_errors),
                        ("far_dte_error", far_dte_errors),
                        ("call25_delta_error", call25_errors),
                        ("put25_delta_error", put25_errors),
                    ):
                        value = surface.get(key)
                        if value is not None:
                            target.append(float(value))

                day_usable = sum(
                    day_status[s]
                    for s in (
                        "bound_exact_quote",
                        "bound_core_quote_changed",
                    )
                )
                day_total = len(rows)

                date_stats[day] = {
                    "index_rows": day_total,
                    "usable_source_rows": day_usable,
                    "usable_source_fraction": (
                        day_usable / day_total
                        if day_total
                        else 0.0
                    ),
                    "status_counts": dict(day_status),
                    "surface_symbol_count": symbol_count,
                    "surface_ready_count": ready_count,
                    "surface_ready_fraction": (
                        ready_count / symbol_count
                        if symbol_count
                        else 0.0
                    ),
                }

                print(
                    f"{i}/{len(sample_dates)} {day}: "
                    f"index={day_total:,} "
                    f"bound={day_usable:,} "
                    f"bind_frac={date_stats[day]['usable_source_fraction']:.4f} "
                    f"symbols={symbol_count} "
                    f"surface_ready={ready_count} "
                    f"surface_frac={date_stats[day]['surface_ready_fraction']:.4f}",
                    flush=True,
                )
    finally:
        conn.close()

    surface_ready_rows = sum(
        1 for r in surface_rows if r["surface_ready"]
    )
    surface_row_count = len(surface_rows)

    bind_fraction = (
        usable_source_rows / total_index_rows
        if total_index_rows
        else 0.0
    )
    surface_ready_fraction = (
        surface_ready_rows / surface_row_count
        if surface_row_count
        else 0.0
    )

    dates_with_any_ready = sum(
        1
        for day, stat in date_stats.items()
        if stat["surface_ready_count"] > 0
    )

    dates_with_usable_bind_ge_95 = sum(
        1
        for stat in date_stats.values()
        if stat["usable_source_fraction"] >= 0.95
    )

    july10 = date_stats.get("2026-07-10")

    blockers = []
    warnings = []

    if total_index_rows == 0:
        blockers.append("zero_sample_index_rows")

    if bind_fraction < 0.90:
        blockers.append(
            f"overall_offset_surface_bind_fraction_below_0_90:{bind_fraction}"
        )
    elif bind_fraction < 0.97:
        warnings.append(
            f"overall_offset_surface_bind_fraction_below_0_97:{bind_fraction}"
        )

    if surface_ready_fraction < 0.60:
        blockers.append(
            f"surface_ready_fraction_below_0_60:{surface_ready_fraction}"
        )
    elif surface_ready_fraction < 0.80:
        warnings.append(
            f"surface_ready_fraction_below_0_80:{surface_ready_fraction}"
        )

    if dates_with_any_ready < int(0.95 * len(sample_dates)):
        blockers.append(
            "sample_dates_with_any_surface_ready_below_95pct:"
            f"{dates_with_any_ready}/{len(sample_dates)}"
        )

    if july10 and july10["surface_ready_count"] == 0:
        warnings.append(
            "2026_07_10_has_no_surface_ready_symbol_despite_partial_row_failures"
        )

    ready = not blockers

    if ready:
        decision = "OFFSET_PRIMARY_HISTORICAL_SURFACE_COVERAGE_CANARY_PROVEN"
        next_gate = (
            "BUILD_FULL_HISTORICAL_PHYSICAL_SURFACE_PANEL_"
            "SKIPPING_UNRESOLVED_OFFSET_ROWS"
        )
    else:
        decision = "OFFSET_PRIMARY_HISTORICAL_SURFACE_COVERAGE_CANARY_BLOCKED"
        next_gate = (
            "RECONCILE_ONLY_DATES_OR_SURFACE_COORDINATES_DRIVING_COVERAGE_LOSS"
        )

    jsonl_path = (
        out_dir / "historical_surface_offset_coverage_canary_rows_v1218.jsonl"
    )
    with jsonl_path.open("w", encoding="utf-8") as fh:
        for row in surface_rows:
            fh.write(
                json.dumps(row, sort_keys=True, default=str) + "\n"
            )

    summary = {
        "artifact_type": (
            "signalforge_historical_surface_offset_coverage_canary_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "calendar_date_count": len(calendar_dates),
        "sample_date_count": len(sample_dates),
        "sample_dates": sample_dates,
        "total_index_rows": total_index_rows,
        "usable_source_rows": usable_source_rows,
        "usable_source_fraction": bind_fraction,
        "exact_quote_bound_rows": exact_quote_rows,
        "core_bound_quote_changed_rows": quote_changed_rows,
        "status_counts": dict(status_counts),
        "surface_row_count": surface_row_count,
        "surface_ready_row_count": surface_ready_rows,
        "surface_ready_fraction": surface_ready_fraction,
        "dates_with_any_surface_ready": dates_with_any_ready,
        "dates_with_usable_bind_ge_95pct": dates_with_usable_bind_ge_95,
        "date_stats": date_stats,
        "surface_blocker_counts": dict(blocker_counts),
        "near_dte_error_median": percentile(near_dte_errors, 0.50),
        "near_dte_error_p95": percentile(near_dte_errors, 0.95),
        "far_dte_error_median": percentile(far_dte_errors, 0.50),
        "far_dte_error_p95": percentile(far_dte_errors, 0.95),
        "call_25d_delta_error_median": percentile(call25_errors, 0.50),
        "call_25d_delta_error_p95": percentile(call25_errors, 0.95),
        "put_25d_delta_error_median": percentile(put25_errors, 0.50),
        "put_25d_delta_error_p95": percentile(put25_errors, 0.95),
        "july10_stats": july10,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "rows_jsonl": str(jsonl_path),
        "full_canonical_scan_used": False,
        "missing_r5_lineage_required": False,
    }
    summary_path = (
        out_dir / "historical_surface_offset_coverage_canary_summary_v1218.json"
    )
    write_json(summary_path, summary)

    contract = {
        "artifact_type": (
            "signalforge_historical_surface_offset_coverage_canary_contract"
        ),
        "runtime_version": VERSION,
        "surface_row_use_rule": (
            "SQLite row is usable when source_offset resolves to the same "
            "date/symbol/expiration/type/strike and canonical row contains "
            "finite delta and IV; bid/ask mismatch is retained as diagnostic "
            "but does not invalidate the physical surface coordinate."
        ),
        "unresolved_offset_row_policy": "skip_and_measure_coverage",
        "near_target_dte": NEAR_TARGET_DTE,
        "far_target_dte": FAR_TARGET_DTE,
        "atm_definition": (
            "mean IV of nearest +0.50 delta call and nearest -0.50 delta put"
        ),
        "skew_definition": (
            "nearest -0.25 delta put IV minus nearest +0.25 delta call IV"
        ),
        "term_slope_definition": (
            "(far ATM IV - near ATM IV) / ((far DTE-near DTE)/365)"
        ),
        "opportunity_restriction_used": False,
        "search_request_restriction_used": False,
        "strategy_family_eligibility_used": False,
    }
    contract_path = (
        out_dir / "historical_surface_offset_coverage_canary_contract_v1218.json"
    )
    write_json(contract_path, contract)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"sample_date_count:            {len(sample_dates)}")
    print(f"total_index_rows:             {total_index_rows}")
    print(f"usable_source_rows:           {usable_source_rows}")
    print(f"usable_source_fraction:       {bind_fraction:.6f}")
    print(f"exact_quote_bound_rows:       {exact_quote_rows}")
    print(f"quote_changed_bound_rows:     {quote_changed_rows}")
    print(f"status_counts:                {dict(status_counts)}")
    print(f"surface_rows:                 {surface_row_count}")
    print(f"surface_ready_rows:           {surface_ready_rows}")
    print(f"surface_ready_fraction:       {surface_ready_fraction:.6f}")
    print(
        f"dates_with_any_ready:         "
        f"{dates_with_any_ready}/{len(sample_dates)}"
    )
    print(
        f"dates_bind_ge_95pct:          "
        f"{dates_with_usable_bind_ge_95}/{len(sample_dates)}"
    )
    print(f"july10_stats:                 {july10}")
    print(
        f"near_dte_error med/p95:       "
        f"{summary['near_dte_error_median']} / "
        f"{summary['near_dte_error_p95']}"
    )
    print(
        f"far_dte_error med/p95:        "
        f"{summary['far_dte_error_median']} / "
        f"{summary['far_dte_error_p95']}"
    )
    print(
        f"25d call delta err med/p95:   "
        f"{summary['call_25d_delta_error_median']} / "
        f"{summary['call_25d_delta_error_p95']}"
    )
    print(
        f"25d put delta err med/p95:    "
        f"{summary['put_25d_delta_error_median']} / "
        f"{summary['put_25d_delta_error_p95']}"
    )
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"rows:                         {jsonl_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
