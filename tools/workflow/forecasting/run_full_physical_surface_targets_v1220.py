
from __future__ import annotations

import argparse
import bisect
import collections
import datetime as dt
import json
import math
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

VERSION = "1.0.220"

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
V1219_SUMMARY_REL = Path(
    "artifacts/current_run/04_physical_surface_coordinate_coverage_diagnostic_v1219/"
    "physical_surface_coordinate_coverage_diagnostic_summary_v1219.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_full_physical_surface_targets_v1220"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

NEAR_TARGET_DTE = 30
FAR_TARGET_DTE = 60
HORIZONS = [5, 10, 20, 40, 60]
TARGET_TOLERANCE_DAYS = 4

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

COORDINATES = {
    "atm_iv_30d": "atm_iv_change",
    "skew_25delta": "skew_25delta_iv_change",
    "atm_term_slope": "atm_term_slope_change",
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
    try:
        return dt.date.fromisoformat(str(v)[:10])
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


def read_bound_row(
    fh,
    file_size: int,
    idx: dict[str, Any],
) -> dict[str, Any] | None:
    try:
        offset = int(idx["source_offset"])
    except Exception:
        return None

    if offset < 0 or offset >= file_size:
        return None

    fh.seek(offset)
    raw = fh.readline()

    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception:
        return None

    if not isinstance(obj, dict):
        return None

    bindings = bind_fields(obj)

    core_ok = (
        str(get_bound(obj, bindings, "quote_date"))[:10]
        == str(idx["quote_date"])[:10]
        and str(get_bound(obj, bindings, "symbol")).upper().strip()
        == str(idx["symbol"]).upper().strip()
        and str(get_bound(obj, bindings, "expiration"))[:10]
        == str(idx["expiration"])[:10]
        and normalize_type(get_bound(obj, bindings, "option_type"))
        == normalize_type(idx["option_type"])
        and roughly_equal(
            get_bound(obj, bindings, "strike"),
            idx["strike"],
        )
    )

    if not core_ok:
        return None

    delta = finite(get_bound(obj, bindings, "delta"))
    iv = finite(get_bound(obj, bindings, "iv"))

    if delta is None or iv is None or iv < 0:
        return None

    return {
        "expiration": parse_date(idx["expiration"]),
        "option_type": normalize_type(idx["option_type"]),
        "strike": float(idx["strike"]),
        "delta": delta,
        "iv": iv,
        "quote_exact": (
            roughly_equal(get_bound(obj, bindings, "bid"), idx["bid"])
            and roughly_equal(get_bound(obj, bindings, "ask"), idx["ask"])
        ),
    }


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


def atm_from_expiry(
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    call = nearest_contract(rows, "call", +0.50)
    put = nearest_contract(rows, "put", -0.50)

    ivs = [
        r["iv"]
        for r in (call, put)
        if r is not None
    ]

    return {
        "atm_iv": sum(ivs) / len(ivs) if ivs else None,
        "side_count": len(ivs),
        "call": call,
        "put": put,
    }


def selected_expiries(
    quote_date: dt.date,
    sql_rows: list[dict[str, Any]],
) -> tuple[str | None, str | None]:
    expiries = sorted({
        str(r["expiration"])[:10]
        for r in sql_rows
        if parse_date(r["expiration"]) is not None
        and parse_date(r["expiration"]) > quote_date
    })

    if not expiries:
        return None, None

    dtes = {
        exp: (parse_date(exp) - quote_date).days
        for exp in expiries
    }

    near = min(
        expiries,
        key=lambda exp: (
            abs(dtes[exp] - NEAR_TARGET_DTE),
            dtes[exp],
        ),
    )
    near_dte = dtes[near]

    far_candidates = [
        exp for exp in expiries
        if dtes[exp] > near_dte
    ]
    far = (
        min(
            far_candidates,
            key=lambda exp: (
                abs(dtes[exp] - FAR_TARGET_DTE),
                dtes[exp],
            ),
        )
        if far_candidates
        else None
    )

    return near, far


def build_surface_row(
    quote_date: dt.date,
    symbol: str,
    near_exp: str | None,
    far_exp: str | None,
    contracts: list[dict[str, Any]],
    sql_contract_count: int,
    usable_contract_count: int,
) -> dict[str, Any]:
    if near_exp is None:
        return {
            "quote_date": quote_date.isoformat(),
            "symbol": symbol,
            "atm_iv_30d": None,
            "skew_25delta": None,
            "atm_term_slope": None,
            "near_expiration": None,
            "far_expiration": None,
            "sql_contract_count": sql_contract_count,
            "usable_contract_count": usable_contract_count,
        }

    near_date = parse_date(near_exp)
    far_date = parse_date(far_exp) if far_exp else None

    near_rows = [
        r for r in contracts
        if r["expiration"] == near_date
    ]
    far_rows = [
        r for r in contracts
        if far_date is not None
        and r["expiration"] == far_date
    ]

    near_dte = (near_date - quote_date).days
    far_dte = (
        (far_date - quote_date).days
        if far_date is not None
        else None
    )

    near_atm = atm_from_expiry(near_rows)
    call25 = nearest_contract(near_rows, "call", +0.25)
    put25 = nearest_contract(near_rows, "put", -0.25)

    skew = (
        put25["iv"] - call25["iv"]
        if put25 is not None and call25 is not None
        else None
    )

    far_atm = (
        atm_from_expiry(far_rows)
        if far_date is not None
        else {
            "atm_iv": None,
            "side_count": 0,
            "call": None,
            "put": None,
        }
    )

    term = None
    if (
        near_atm["atm_iv"] is not None
        and far_atm["atm_iv"] is not None
        and far_dte is not None
        and far_dte > near_dte
    ):
        term = (
            far_atm["atm_iv"] - near_atm["atm_iv"]
        ) / (
            (far_dte - near_dte) / 365.0
        )

    return {
        "quote_date": quote_date.isoformat(),
        "symbol": symbol,
        "atm_iv_30d": near_atm["atm_iv"],
        "skew_25delta": skew,
        "atm_term_slope": term,
        "near_expiration": near_exp,
        "near_dte": near_dte,
        "near_dte_error": abs(near_dte - NEAR_TARGET_DTE),
        "far_expiration": far_exp,
        "far_dte": far_dte,
        "far_dte_error": (
            abs(far_dte - FAR_TARGET_DTE)
            if far_dte is not None
            else None
        ),
        "near_atm_side_count": near_atm["side_count"],
        "far_atm_side_count": far_atm["side_count"],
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
        "call50_delta_error": (
            abs(near_atm["call"]["delta"] - 0.50)
            if near_atm["call"] is not None
            else None
        ),
        "put50_delta_error": (
            abs(near_atm["put"]["delta"] + 0.50)
            if near_atm["put"] is not None
            else None
        ),
        "sql_contract_count": sql_contract_count,
        "usable_contract_count": usable_contract_count,
        "usable_contract_fraction": (
            usable_contract_count / sql_contract_count
            if sql_contract_count
            else 0.0
        ),
        "quote_changed_usable_count": sum(
            1 for r in contracts
            if not r["quote_exact"]
        ),
    }


def process_date(
    conn: sqlite3.Connection,
    fh,
    file_size: int,
    day: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    qd = parse_date(day)
    sql_rows_raw = conn.execute(
        """
        SELECT quote_date, symbol, expiration, option_type,
               strike, bid, ask, underlying, source_offset
        FROM quotes
        WHERE quote_date = ?
        ORDER BY symbol, expiration, strike, option_type
        """,
        (day,),
    ).fetchall()

    sql_by_symbol = collections.defaultdict(list)
    for r in sql_rows_raw:
        sql_by_symbol[str(r["symbol"]).upper().strip()].append(dict(r))

    output = []
    status = collections.Counter()

    for symbol, sql_rows in sorted(sql_by_symbol.items()):
        near_exp, far_exp = selected_expiries(qd, sql_rows)

        wanted_expiries = {x for x in (near_exp, far_exp) if x is not None}
        selected_sql = [
            r for r in sql_rows
            if str(r["expiration"])[:10] in wanted_expiries
        ]

        # Seek in source-offset order to minimize disk movement.
        selected_sql.sort(
            key=lambda r: int(r["source_offset"])
            if r["source_offset"] is not None
            else -1
        )

        contracts = []
        for idx in selected_sql:
            rec = read_bound_row(fh, file_size, idx)
            if rec is None:
                status["unresolved_selected_contract"] += 1
                continue
            contracts.append(rec)
            status["usable_selected_contract"] += 1
            if not rec["quote_exact"]:
                status["quote_changed_selected_contract"] += 1

        output.append(
            build_surface_row(
                qd,
                symbol,
                near_exp,
                far_exp,
                contracts,
                len(selected_sql),
                len(contracts),
            )
        )

    meta = {
        "quote_date": day,
        "index_row_count": len(sql_rows_raw),
        "symbol_count": len(sql_by_symbol),
        "surface_row_count": len(output),
        "status_counts": dict(status),
    }
    return output, meta


def load_all_partitions(partition_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for path in sorted(partition_dir.glob("*.jsonl")):
        with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                obj = json.loads(s)
                if isinstance(obj, dict):
                    rows.append(obj)
    return rows


def process_bounded_source(
    source_path: Path,
    decision_date: str,
    symbols: set[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Bounded adapter over the same build_surface_row mathematics."""
    qd = parse_date(decision_date)
    if qd is None:
        raise RuntimeError("bounded decision date is invalid")
    by_symbol: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    with source_path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line_no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue
            b = bind_fields(obj)
            day = parse_date(get_bound(obj, b, "quote_date"))
            sym = str(get_bound(obj, b, "symbol") or "").upper().strip()
            if day != qd or sym not in symbols:
                continue
            exp = parse_date(get_bound(obj, b, "expiration"))
            typ = normalize_type(get_bound(obj, b, "option_type"))
            strike = finite(get_bound(obj, b, "strike"))
            delta = finite(get_bound(obj, b, "delta"))
            iv = finite(get_bound(obj, b, "iv"))
            if exp is None or typ is None or strike is None or delta is None or iv is None or iv < 0:
                continue
            by_symbol[sym].append({
                "expiration": exp, "option_type": typ, "strike": strike,
                "delta": delta, "iv": iv, "quote_exact": True,
            })
    missing = sorted(symbols - set(by_symbol))
    output = []
    for sym in sorted(symbols):
        rows = by_symbol.get(sym, [])
        expiry_rows = [{"expiration": r["expiration"]} for r in rows]
        near, far = selected_expiries(qd, expiry_rows)
        wanted = {x for x in (near, far) if x is not None}
        selected = [r for r in rows if r["expiration"].isoformat() in wanted]
        out = build_surface_row(qd, sym, near, far, selected, len(selected), len(selected))
        out["scenario_atm_iv"] = out.get("atm_iv_30d")
        out["scenario_skew_25delta"] = out.get("skew_25delta")
        out["scenario_atm_term_slope_per_year"] = out.get("atm_term_slope")
        output.append(out)
    return output, {
        "quote_date": decision_date,
        "requested_symbol_count": len(symbols),
        "processed_symbol_count": len(output),
        "missing_symbols": missing,
        "source_contract_count": sum(len(v) for v in by_symbol.values()),
    }


def quality_snapshot(
    row: dict[str, Any],
    coord: str,
) -> dict[str, Any]:
    base = {
        "near_dte_error": row.get("near_dte_error"),
        "far_dte_error": row.get("far_dte_error"),
        "near_atm_side_count": row.get("near_atm_side_count"),
        "far_atm_side_count": row.get("far_atm_side_count"),
        "usable_contract_fraction": row.get("usable_contract_fraction"),
    }
    if coord == "skew_25delta":
        base.update({
            "call25_delta_error": row.get("call25_delta_error"),
            "put25_delta_error": row.get("put25_delta_error"),
        })
    if coord == "atm_iv_30d":
        base.update({
            "call50_delta_error": row.get("call50_delta_error"),
            "put50_delta_error": row.get("put50_delta_error"),
        })
    return base


def build_forward_targets(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    by_symbol = collections.defaultdict(list)
    for row in rows:
        d = parse_date(row.get("quote_date"))
        if d is None:
            continue
        row["_date"] = d
        by_symbol[str(row["symbol"])].append(row)

    for symbol in by_symbol:
        by_symbol[symbol].sort(key=lambda r: r["_date"])

    coverage = {
        coord: {
            h: {
                "eligible_current_rows": 0,
                "target_found_rows": 0,
                "missing_target_rows": 0,
                "actual_lags": [],
            }
            for h in HORIZONS
        }
        for coord in COORDINATES
    }

    output = []

    for symbol, srows in sorted(by_symbol.items()):
        coord_series = {}
        for coord in COORDINATES:
            series = [
                (r["_date"], r)
                for r in srows
                if finite(r.get(coord)) is not None
            ]
            coord_series[coord] = {
                "dates": [x[0] for x in series],
                "rows": [x[1] for x in series],
            }

        for current in srows:
            out = {
                k: v for k, v in current.items()
                if k != "_date"
            }
            current_date = current["_date"]
            targets = {}

            for coord, change_name in COORDINATES.items():
                current_value = finite(current.get(coord))
                if current_value is None:
                    continue

                series = coord_series[coord]
                dates = series["dates"]
                coord_rows = series["rows"]

                for horizon in HORIZONS:
                    cov = coverage[coord][horizon]
                    cov["eligible_current_rows"] += 1

                    desired = current_date + dt.timedelta(days=horizon)
                    latest = desired + dt.timedelta(days=TARGET_TOLERANCE_DAYS)

                    pos = bisect.bisect_left(dates, desired)
                    key = f"{coord}|{horizon}"

                    if pos >= len(dates) or dates[pos] > latest:
                        cov["missing_target_rows"] += 1
                        targets[key] = {
                            "target_found": False,
                            "requested_horizon_days": horizon,
                            "target_date_requested": desired.isoformat(),
                            "target_date_actual": None,
                            "actual_lag_days": None,
                            "current_value": current_value,
                            "future_value": None,
                            "change": None,
                            "change_field": change_name,
                            "current_quality": quality_snapshot(current, coord),
                            "future_quality": None,
                        }
                        continue

                    future = coord_rows[pos]
                    future_date = dates[pos]
                    future_value = finite(future.get(coord))
                    actual_lag = (future_date - current_date).days

                    cov["target_found_rows"] += 1
                    cov["actual_lags"].append(actual_lag)

                    targets[key] = {
                        "target_found": True,
                        "requested_horizon_days": horizon,
                        "target_date_requested": desired.isoformat(),
                        "target_date_actual": future_date.isoformat(),
                        "actual_lag_days": actual_lag,
                        "current_value": current_value,
                        "future_value": future_value,
                        "change": future_value - current_value,
                        "change_field": change_name,
                        "current_quality": quality_snapshot(current, coord),
                        "future_quality": quality_snapshot(future, coord),
                    }

            out["forward_targets"] = targets
            output.append(out)

    summary = {}
    for coord, by_h in coverage.items():
        summary[coord] = {}
        for horizon, cov in by_h.items():
            eligible = cov["eligible_current_rows"]
            found = cov["target_found_rows"]
            lags = cov["actual_lags"]
            summary[coord][str(horizon)] = {
                "eligible_current_rows": eligible,
                "target_found_rows": found,
                "target_coverage_fraction": (
                    found / eligible if eligible else 0.0
                ),
                "missing_target_rows": cov["missing_target_rows"],
                "actual_lag_min": min(lags) if lags else None,
                "actual_lag_median": (
                    sorted(lags)[len(lags) // 2]
                    if lags else None
                ),
                "actual_lag_max": max(lags) if lags else None,
            }

    for row in rows:
        row.pop("_date", None)

    return output, summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--source-path")
    ap.add_argument("--decision-date")
    ap.add_argument("--symbols-file")
    ap.add_argument("--bounded-output", type=Path)
    args = ap.parse_args()

    if args.source_path or args.decision_date or args.symbols_file or args.bounded_output:
        if not all((args.source_path, args.decision_date, args.symbols_file, args.bounded_output)):
            raise RuntimeError("bounded mode requires source, decision date, symbols file, and output")
        source = Path(args.source_path).resolve()
        if not source.is_file():
            raise RuntimeError(f"missing bounded source: {source}")
        symbols = {
            line.strip().upper() for line in Path(args.symbols_file).read_text(encoding="utf-8-sig").splitlines()
            if line.strip()
        }
        if not symbols:
            raise RuntimeError("bounded symbol scope must not be empty")
        rows, meta = process_bounded_source(source, args.decision_date, symbols)
        if meta["processed_symbol_count"] != len(symbols) or meta["missing_symbols"]:
            raise RuntimeError(f"bounded symbol coverage incomplete: {meta['missing_symbols'][:5]}")
        out = args.bounded_output.resolve()
        historical = (Path(args.repo).resolve() / OUT_DIR_REL).resolve()
        if out == historical or historical in out.parents:
            raise RuntimeError("bounded output cannot target historical output")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
        write_json(out.with_suffix(".meta.json"), {"version": VERSION, "producer": __file__, "source": str(source), **meta})
        print(json.dumps({"mode": "bounded", **meta, "output": str(out)}, sort_keys=True))
        return 0

    repo = Path(args.repo).resolve()

    required = {
        "db": repo / INDEX_DB_REL,
        "canonical": repo / CANONICAL_REL,
        "calendar": repo / CALENDAR_REL,
        "v1219_summary": repo / V1219_SUMMARY_REL,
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

    s1219 = read_json(required["v1219_summary"])
    if s1219.get("decision") != "INDEPENDENT_PHYSICAL_SURFACE_COORDINATE_COVERAGE_PROVEN":
        raise RuntimeError("v1.0.219 independent coordinate coverage is not proven")

    calendar = read_json(required["calendar"])
    dates = sorted(set(calendar.get("dates") or []))
    if len(dates) != 1285:
        raise RuntimeError(f"calendar changed: {len(dates)} != 1285")

    out_dir = repo / OUT_DIR_REL
    partition_dir = out_dir / "surface_partitions"
    partition_dir.mkdir(parents=True, exist_ok=True)

    if args.rebuild:
        for p in partition_dir.glob("*.jsonl"):
            p.unlink()
        for p in partition_dir.glob("*.meta.json"):
            p.unlink()

    print("--- full physical surface panels + forward targets v1.0.220 ---")
    print(f"calendar dates:               {len(dates)}")
    print(f"range:                        {dates[0]} .. {dates[-1]}")
    print(f"canonical source:             {required['canonical']}")
    print("full canonical scan:          NO")
    print("selected expiries only:       YES")
    print("resume:                       PER-DATE COMPACT PARTITION")
    print(f"horizons:                     {HORIZONS}")
    print(f"future tolerance:             +{TARGET_TOLERANCE_DAYS} calendar days")
    print("hard skew quality filter:     NO")
    print("hard term quality filter:     NO")
    print()

    existing = {
        p.stem
        for p in partition_dir.glob("*.jsonl")
    }
    remaining = [d for d in dates if d not in existing]

    print(f"already complete dates:       {len(dates) - len(remaining)}")
    print(f"remaining dates:              {len(remaining)}")
    print()

    conn = sqlite_readonly(required["db"])
    file_size = required["canonical"].stat().st_size

    build_meta = {}

    try:
        with required["canonical"].open("rb") as fh:
            for i, day in enumerate(remaining, 1):
                # Re-check disk safety periodically.
                if i == 1 or i % 50 == 0:
                    free_gib = shutil.disk_usage(repo).free / (1024**3)
                    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
                        raise RuntimeError(
                            f"disk safety floor failed during build at {day}"
                        )

                rows, meta = process_date(
                    conn,
                    fh,
                    file_size,
                    day,
                )

                part_path = partition_dir / f"{day}.jsonl"
                with part_path.open("w", encoding="utf-8") as out:
                    for row in rows:
                        out.write(
                            json.dumps(row, sort_keys=True, default=str)
                            + "\n"
                        )

                meta_path = partition_dir / f"{day}.meta.json"
                write_json(meta_path, meta)
                build_meta[day] = meta

                if (
                    i <= 5
                    or i % 25 == 0
                    or i == len(remaining)
                ):
                    usable = (
                        meta["status_counts"].get(
                            "usable_selected_contract",
                            0,
                        )
                    )
                    unresolved = (
                        meta["status_counts"].get(
                            "unresolved_selected_contract",
                            0,
                        )
                    )
                    print(
                        f"{i}/{len(remaining)} {day}: "
                        f"symbols={meta['symbol_count']} "
                        f"usable_selected={usable:,} "
                        f"unresolved_selected={unresolved:,}",
                        flush=True,
                    )
    finally:
        conn.close()

    # Verify all partitions physically exist before target construction.
    missing_parts = [
        d for d in dates
        if not (partition_dir / f"{d}.jsonl").is_file()
    ]
    if missing_parts:
        raise RuntimeError(
            f"surface partition build incomplete; missing {len(missing_parts)} dates"
        )

    print()
    print("--- combine compact surface partitions ---")
    surface_rows = load_all_partitions(partition_dir)
    print(f"surface rows:                 {len(surface_rows):,}")

    full_surface_path = (
        out_dir / "historical_physical_surface_panel_v1220.jsonl"
    )
    with full_surface_path.open("w", encoding="utf-8") as out:
        for row in sorted(
            surface_rows,
            key=lambda r: (r["quote_date"], r["symbol"]),
        ):
            out.write(
                json.dumps(row, sort_keys=True, default=str) + "\n"
            )

    coord_counts = {
        coord: sum(
            1 for r in surface_rows
            if finite(r.get(coord)) is not None
        )
        for coord in COORDINATES
    }
    date_count_by_coord = {
        coord: len({
            r["quote_date"]
            for r in surface_rows
            if finite(r.get(coord)) is not None
        })
        for coord in COORDINATES
    }
    symbol_count_by_coord = {
        coord: len({
            r["symbol"]
            for r in surface_rows
            if finite(r.get(coord)) is not None
        })
        for coord in COORDINATES
    }

    print("--- build forward physical targets ---")
    target_rows, target_coverage = build_forward_targets(surface_rows)

    targets_path = (
        out_dir / "historical_physical_surface_forward_targets_v1220.jsonl"
    )
    with targets_path.open("w", encoding="utf-8") as out:
        for row in sorted(
            target_rows,
            key=lambda r: (r["quote_date"], r["symbol"]),
        ):
            out.write(
                json.dumps(row, sort_keys=True, default=str) + "\n"
            )

    blockers = []
    warnings = []

    for coord in COORDINATES:
        if coord_counts[coord] == 0:
            blockers.append(f"zero_full_history_rows_for:{coord}")
        if date_count_by_coord[coord] < 1000:
            blockers.append(
                f"full_history_coordinate_date_coverage_below_1000:"
                f"{coord}:{date_count_by_coord[coord]}"
            )

    # We expect right-edge censoring at longer horizons, so coverage gates are
    # intentionally modest. The next stage needs enough OOS examples, not
    # perfect target coverage.
    for coord in COORDINATES:
        for horizon in HORIZONS:
            rec = target_coverage[coord][str(horizon)]
            if rec["target_found_rows"] < 1000:
                blockers.append(
                    f"forward_target_count_below_1000:"
                    f"{coord}:{horizon}:{rec['target_found_rows']}"
                )
            if rec["target_coverage_fraction"] < 0.50:
                warnings.append(
                    f"forward_target_coverage_below_0_50:"
                    f"{coord}:{horizon}:{rec['target_coverage_fraction']}"
                )

    ready = not blockers

    if ready:
        decision = "FULL_PHYSICAL_SURFACE_PANELS_AND_FORWARD_TARGETS_PROVEN"
        next_gate = (
            "JOIN_HISTORICAL_FORECAST_OUTPUTS_AND_RUN_EXPANDING_WALK_FORWARD_CALIBRATION"
        )
    else:
        decision = "FULL_PHYSICAL_SURFACE_TARGET_BUILD_BLOCKED"
        next_gate = (
            "RECONCILE_ONLY_COORDINATE_OR_HORIZON_WITH_INSUFFICIENT_TARGET_COVERAGE"
        )

    summary = {
        "artifact_type": (
            "signalforge_full_physical_surface_targets_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "calendar_date_count": len(dates),
        "calendar_first_date": dates[0],
        "calendar_last_date": dates[-1],
        "surface_row_count": len(surface_rows),
        "coordinate_row_counts": coord_counts,
        "coordinate_date_counts": date_count_by_coord,
        "coordinate_symbol_counts": symbol_count_by_coord,
        "forward_target_coverage": target_coverage,
        "horizons": HORIZONS,
        "target_tolerance_days": TARGET_TOLERANCE_DAYS,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "surface_panel": str(full_surface_path),
        "forward_targets": str(targets_path),
        "partition_dir": str(partition_dir),
        "next_gate": next_gate,
    }
    summary_path = (
        out_dir / "full_physical_surface_targets_summary_v1220.json"
    )
    write_json(summary_path, summary)

    contract = {
        "artifact_type": (
            "signalforge_full_physical_surface_targets_contract"
        ),
        "runtime_version": VERSION,
        "atm_iv_definition": (
            "near expiry nearest 30 DTE; mean IV of available nearest "
            "+0.50 delta call and nearest -0.50 delta put; side count retained"
        ),
        "skew_definition": (
            "near expiry nearest 30 DTE; nearest -0.25 delta put IV minus "
            "nearest +0.25 delta call IV; delta errors retained"
        ),
        "term_slope_definition": (
            "far expiry later than near and nearest 60 DTE; "
            "(far ATM IV - near ATM IV)/((far DTE-near DTE)/365)"
        ),
        "forward_target_rule": (
            "for each coordinate independently, first available observation "
            "on or after current_date+horizon and no later than +4 calendar days"
        ),
        "hard_quality_filter_used": False,
        "quality_at_current_and_future_retained": True,
        "unresolved_source_offset_policy": "skip_contract_and_measure_coverage",
        "opportunity_restriction_used": False,
        "search_request_restriction_used": False,
        "strategy_family_eligibility_used": False,
    }
    contract_path = (
        out_dir / "full_physical_surface_targets_contract_v1220.json"
    )
    write_json(contract_path, contract)

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"calendar_date_count:          {len(dates)}")
    print(f"surface_row_count:            {len(surface_rows)}")
    print(f"coordinate_row_counts:        {coord_counts}")
    print(f"coordinate_date_counts:       {date_count_by_coord}")
    print(f"coordinate_symbol_counts:     {symbol_count_by_coord}")
    print("--- forward target coverage ---")
    for coord in COORDINATES:
        for horizon in HORIZONS:
            rec = target_coverage[coord][str(horizon)]
            print(
                f"  {coord} h={horizon}: "
                f"eligible={rec['eligible_current_rows']} "
                f"found={rec['target_found_rows']} "
                f"coverage={rec['target_coverage_fraction']:.6f} "
                f"lag={rec['actual_lag_min']}/"
                f"{rec['actual_lag_median']}/"
                f"{rec['actual_lag_max']}"
            )
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"surface_panel:                {full_surface_path}")
    print(f"forward_targets:              {targets_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
