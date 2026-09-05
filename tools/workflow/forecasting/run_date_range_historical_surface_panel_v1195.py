
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import csv
import importlib
import json
import math
import os
import re
import shutil
import sys
import traceback
from datetime import date, datetime
from pathlib import Path
from typing import Any

VERSION = "1.0.195"
MAX_DATE = "2026-08-27"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
V192_SUMMARY_REL = Path(
    "artifacts/current_run/04_standalone_chain_loader_parity_pilot_v1192/"
    "standalone_chain_loader_parity_pilot_summary_v1192.json"
)
V193_SUMMARY_REL = Path(
    "artifacts/current_run/04_physical_surface_observation_materializer_v1193/"
    "physical_surface_observation_materializer_summary_v1193.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_date_range_historical_surface_panel_v1195"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TARGET_NEAR_DTE = 30.0
TARGET_FAR_DTE = 60.0

DATE_ALIASES = {
    "date",
    "day",
    "as_of",
    "as_of_date",
    "quote_date",
    "trade_date",
    "decision_date",
    "quote_datetime",
    "trade_datetime",
    "datetime",
    "timestamp",
    "quote_timestamp",
    "trade_timestamp",
    "snapshot_date",
    "snapshot_datetime",
    "observation_date",
    "observation_datetime",
    "event_date",
}

# Never treat contract expiration as an observation calendar.
DATE_FIELD_EXCLUSIONS = {
    "expiration",
    "expiration_date",
    "expiry",
    "expiry_date",
}

FILE_EXTS = {".parquet", ".pq", ".csv", ".jsonl", ".json"}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected object")
            yield obj


def nk(v: Any) -> str:
    return str(v).strip().lower().replace("-", "_").replace(" ", "_")


def finite_float(v: Any) -> float | None:
    try:
        x = float(v)
    except Exception:
        return None
    return x if math.isfinite(x) else None


def parse_date(v: Any) -> date | None:
    if v in (None, ""):
        return None
    s = str(v).strip()

    if "T" in s:
        s = s.split("T", 1)[0]
    if " " in s and len(s) >= 10:
        s = s[:10]

    if len(s) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", s):
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").date()
        except Exception:
            pass

    digits = re.sub(r"\D", "", s)
    if len(digits) >= 8:
        token = digits[:8]
        try:
            return datetime.strptime(token, "%Y%m%d").date()
        except Exception:
            pass

    return None


def classify_right(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in {"c", "call", "calls"} or "call" in s:
        return "call"
    if s in {"p", "put", "puts"} or "put" in s:
        return "put"
    return None


def row_symbol(row: dict[str, Any]) -> str | None:
    for key, value in row.items():
        if nk(key) in {"symbol", "ticker", "underlying"} and value not in (None, ""):
            return str(value).upper().strip()
    return None


def current_chain_symbols(path: Path) -> list[str]:
    symbols = set()
    rows = 0
    for row in iter_jsonl(path):
        rows += 1
        sym = row_symbol(row)
        if sym:
            symbols.add(sym)

    if rows != 168416:
        raise RuntimeError(
            f"accepted current chain row count changed: {rows} != 168416"
        )

    if len(symbols) != 193:
        raise RuntimeError(
            f"accepted current chain symbol count changed: {len(symbols)} != 193"
        )

    return sorted(symbols)


def extract_dates_from_filename(path: Path) -> set[str]:
    out = set()
    text = "/".join(path.parts)
    for m in re.finditer(
        r"(?<!\d)(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)(?!\d)",
        text,
    ):
        token = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        d = parse_date(token)
        if d is not None and d <= parse_date(MAX_DATE):
            out.add(d.isoformat())
    return out


def date_columns_from_names(names: list[str]) -> list[str]:
    out = []
    for name in names:
        normalized = nk(name)
        if normalized in DATE_FIELD_EXCLUSIONS:
            continue
        if normalized in DATE_ALIASES:
            out.append(name)
    return out


def parquet_schema_date_columns(path: Path) -> list[str]:
    try:
        import pyarrow.parquet as pq
    except Exception:
        return []

    try:
        pf = pq.ParquetFile(path)
        return date_columns_from_names(list(pf.schema_arrow.names))
    except Exception:
        return []


def parquet_dates(path: Path, columns: list[str]) -> tuple[set[str], dict[str, Any]]:
    try:
        import pyarrow.parquet as pq
    except Exception as exc:
        return set(), {"error": f"pyarrow unavailable: {exc}"}

    out = set()
    column_counts = {}

    try:
        pf = pq.ParquetFile(path)
    except Exception as exc:
        return set(), {"error": f"ParquetFile failed: {exc}"}

    for col in columns:
        before = len(out)
        try:
            # Read only the physical observation-date column; never load the
            # option-chain payload during calendar discovery.
            table = pf.read(columns=[col])
            values = table.column(0).to_pylist()
        except Exception as exc:
            column_counts[col] = {
                "error": str(exc),
                "new_dates": 0,
            }
            continue

        for value in values:
            d = parse_date(value)
            if d is not None and d <= parse_date(MAX_DATE):
                out.add(d.isoformat())

        column_counts[col] = {
            "new_dates": len(out) - before,
            "total_dates_after_column": len(out),
        }

    return out, {
        "columns": columns,
        "column_counts": column_counts,
        "date_count": len(out),
    }


def csv_schema_date_columns(path: Path) -> list[str]:
    try:
        with path.open(
            "r",
            encoding="utf-8-sig",
            errors="ignore",
            newline="",
        ) as f:
            reader = csv.reader(f)
            header = next(reader, None)
    except Exception:
        return []

    if not header:
        return []
    return date_columns_from_names([str(x) for x in header])


def csv_dates(path: Path, columns: list[str]) -> tuple[set[str], dict[str, Any]]:
    out = set()
    try:
        with path.open(
            "r",
            encoding="utf-8-sig",
            errors="ignore",
            newline="",
        ) as f:
            reader = csv.DictReader(f)
            for row in reader:
                for col in columns:
                    d = parse_date(row.get(col))
                    if d is not None and d <= parse_date(MAX_DATE):
                        out.add(d.isoformat())
    except Exception as exc:
        return set(), {"error": str(exc), "columns": columns}

    return out, {
        "columns": columns,
        "date_count": len(out),
    }


def json_schema_date_columns(path: Path) -> list[str]:
    sample = None
    try:
        if path.suffix.lower() == ".jsonl":
            sample = next(iter_jsonl(path), None)
        else:
            payload = read_json(path)
            if isinstance(payload, list) and payload:
                sample = next((x for x in payload if isinstance(x, dict)), None)
            elif isinstance(payload, dict):
                for key in ("rows", "data", "records"):
                    if isinstance(payload.get(key), list):
                        sample = next(
                            (x for x in payload[key] if isinstance(x, dict)),
                            None,
                        )
                        break
                if sample is None:
                    sample = payload
    except Exception:
        return []

    if not isinstance(sample, dict):
        return []
    return date_columns_from_names(list(sample.keys()))


def json_dates(path: Path, columns: list[str]) -> tuple[set[str], dict[str, Any]]:
    out = set()
    try:
        if path.suffix.lower() == ".jsonl":
            iterator = iter_jsonl(path)
        else:
            payload = read_json(path)
            if isinstance(payload, list):
                iterator = (x for x in payload if isinstance(x, dict))
            elif isinstance(payload, dict):
                for key in ("rows", "data", "records"):
                    if isinstance(payload.get(key), list):
                        iterator = (
                            x for x in payload[key] if isinstance(x, dict)
                        )
                        break
                else:
                    iterator = iter([payload])
            else:
                return set(), {"columns": columns, "date_count": 0}

        for row in iterator:
            for col in columns:
                d = parse_date(row.get(col))
                if d is not None and d <= parse_date(MAX_DATE):
                    out.add(d.isoformat())
    except Exception as exc:
        return set(), {"error": str(exc), "columns": columns}

    return out, {
        "columns": columns,
        "date_count": len(out),
    }


def discover_dates(
    authority: Path,
    candidate_symbols: list[str],
) -> tuple[list[str], dict[str, Any]]:
    # v1.0.195 intentionally ignores symbol naming conventions. v1.0.194
    # proved those conventions are not reliable for this normalized authority.
    all_files = sorted(
        p
        for p in authority.rglob("*")
        if p.is_file() and p.suffix.lower() in FILE_EXTS
    )

    if not all_files:
        raise RuntimeError(f"no authority data files found under {authority}")

    filename_dates = set()
    for path in all_files:
        filename_dates.update(extract_dates_from_filename(path))

    schema_inventory = []
    candidate_files = []

    # Pass 1 is schema-only and cheap. Find physical observation date columns
    # across the authority without reading payload columns.
    for path in all_files:
        ext = path.suffix.lower()

        if ext in {".parquet", ".pq"}:
            columns = parquet_schema_date_columns(path)
            file_type = "parquet"
        elif ext == ".csv":
            columns = csv_schema_date_columns(path)
            file_type = "csv"
        elif ext in {".json", ".jsonl"}:
            columns = json_schema_date_columns(path)
            file_type = "json"
        else:
            columns = []
            file_type = ext

        rec = {
            "path": str(path),
            "file_type": file_type,
            "date_columns": columns,
        }
        schema_inventory.append(rec)

        if columns:
            candidate_files.append((path, columns, file_type))

    if not candidate_files and len(filename_dates) < 100:
        observed_column_names = sorted({
            col
            for rec in schema_inventory
            for col in rec.get("date_columns", [])
        })
        raise RuntimeError(
            "authority schema scan found no observation-date columns and "
            f"filenames expose only {len(filename_dates)} dates; "
            f"recognized_aliases={sorted(DATE_ALIASES)}; "
            f"observed_date_columns={observed_column_names}"
        )

    dates = set(filename_dates)
    read_evidence = []
    stable_after = None
    previous_count = len(dates)
    no_growth_streak = 0

    # Pass 2 reads only discovered date columns. Keep scanning until the union
    # is stable across several independent files after a real calendar has
    # emerged. If different files extend the calendar, continue.
    for idx, (path, columns, file_type) in enumerate(candidate_files, 1):
        if file_type == "parquet":
            file_dates, details = parquet_dates(path, columns)
        elif file_type == "csv":
            file_dates, details = csv_dates(path, columns)
        else:
            file_dates, details = json_dates(path, columns)

        before = len(dates)
        dates.update(file_dates)
        growth = len(dates) - before

        read_evidence.append({
            "path": str(path),
            "file_type": file_type,
            "date_columns": columns,
            "file_date_count": len(file_dates),
            "union_before": before,
            "union_after": len(dates),
            "growth": growth,
            "details": details,
        })

        if growth == 0:
            no_growth_streak += 1
        else:
            no_growth_streak = 0

        # A single long-history stream often contains the full calendar. Do not
        # stop merely at 100 dates; require a substantial calendar plus repeated
        # no-growth confirmation across additional physical files.
        if len(dates) >= 500 and no_growth_streak >= 8:
            stable_after = idx
            break

        previous_count = len(dates)

    dates = sorted(
        d
        for d in dates
        if parse_date(d) is not None
        and parse_date(d) <= parse_date(MAX_DATE)
    )

    evidence = {
        "authority_file_count": len(all_files),
        "candidate_symbol_count": len(candidate_symbols),
        "calendar_discovery_mode": (
            "schema_first_authority_observation_date_column_projection"
        ),
        "symbol_filename_matching_used": False,
        "filename_date_count": len(filename_dates),
        "schema_file_count": len(schema_inventory),
        "files_with_observation_date_columns": len(candidate_files),
        "recognized_date_aliases": sorted(DATE_ALIASES),
        "excluded_date_fields": sorted(DATE_FIELD_EXCLUSIONS),
        "schema_inventory": schema_inventory,
        "date_column_reads": read_evidence,
        "stable_after_candidate_file": stable_after,
        "discovered_date_count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
    }

    if len(dates) < 100:
        raise RuntimeError(
            f"historical date discovery recovered only {len(dates)} dates after "
            f"schema-first scan of {len(all_files)} authority files and "
            f"{len(candidate_files)} date-bearing files; refuse partial calendar"
        )

    return dates, evidence


def import_producer(repo: Path):
    source = repo / SOURCE_REL
    module_dir = str(source.parent)
    if module_dir not in sys.path:
        sys.path.insert(0, module_dir)

    module_name = source.stem
    if module_name in sys.modules:
        del sys.modules[module_name]

    mod = importlib.import_module(module_name)
    if not hasattr(mod, "merge_symbol"):
        raise RuntimeError("accepted producer has no merge_symbol")
    if not hasattr(mod, "DAY"):
        raise RuntimeError("accepted producer has no DAY global")
    return mod


def normalize_merge_result(result: Any) -> list[dict[str, Any]]:
    if result is None:
        return []

    if isinstance(result, dict):
        for key in ("rows", "records", "data", "merged_rows", "chain_rows"):
            value = result.get(key)
            if isinstance(value, list):
                return [dict(x) for x in value if isinstance(x, dict)]

    if isinstance(result, (list, tuple)):
        if all(isinstance(x, dict) for x in result):
            return [dict(x) for x in result]
        for item in result:
            if isinstance(item, list) and all(isinstance(x, dict) for x in item):
                return [dict(x) for x in item]

    if hasattr(result, "to_dict") and callable(result.to_dict):
        try:
            rows = result.to_dict(orient="records")
            if isinstance(rows, list):
                return [dict(x) for x in rows]
        except Exception:
            pass

    raise RuntimeError(
        f"unrecognized merge_symbol result: {type(result).__name__}"
    )


def find_field(row: dict[str, Any], aliases: set[str]) -> Any:
    for key, value in row.items():
        if nk(key) in aliases:
            return value
    return None


def normalize_contract(row: dict[str, Any], decision_date: str) -> dict[str, Any] | None:
    symbol = find_field(row, {"symbol", "ticker", "underlying"})
    exp = find_field(row, {"expiration", "expiry", "expiration_date"})
    right = find_field(row, {"right", "option_type", "put_call", "type"})
    strike = finite_float(find_field(row, {"strike"}))
    delta = finite_float(find_field(row, {"delta"}))
    iv = finite_float(find_field(row, {"implied_volatility", "iv"}))
    dte = finite_float(find_field(row, {"dte", "days_to_expiration", "days_to_expiry"}))
    cid = find_field(
        row,
        {"contract_id", "contract", "option_symbol", "osi_symbol", "occ_symbol"},
    )

    exp_d = parse_date(exp)
    dec_d = parse_date(decision_date)
    r = classify_right(right)

    if (
        symbol in (None, "")
        or exp_d is None
        or dec_d is None
        or r is None
        or strike is None
        or strike <= 0
        or delta is None
        or iv is None
        or iv <= 0
    ):
        return None

    if dte is None:
        dte = float((exp_d - dec_d).days)

    if dte <= 0:
        return None

    return {
        "symbol": str(symbol).upper().strip(),
        "expiration": exp_d.isoformat(),
        "dte": dte,
        "right": r,
        "strike": strike,
        "delta": delta,
        "implied_volatility": iv,
        "contract_id": None if cid in (None, "") else str(cid),
    }


def nearest_delta(
    rows: list[dict[str, Any]],
    right: str,
    target: float,
) -> dict[str, Any] | None:
    xs = [x for x in rows if x["right"] == right]
    if not xs:
        return None
    xs.sort(
        key=lambda x: (
            abs(x["delta"] - target),
            x["strike"],
            x["contract_id"] or "",
        )
    )
    x = xs[0]
    return {
        "contract_id": x["contract_id"],
        "strike": x["strike"],
        "delta": x["delta"],
        "delta_error": abs(x["delta"] - target),
        "iv": x["implied_volatility"],
    }


def expiry_surface(
    expiration: str,
    rows: list[dict[str, Any]],
    target_dte: float,
    need_25: bool,
) -> dict[str, Any] | None:
    if not rows:
        return None
    dte = sum(x["dte"] for x in rows) / len(rows)

    ac = nearest_delta(rows, "call", +0.50)
    ap = nearest_delta(rows, "put", -0.50)
    if ac is None or ap is None:
        return None

    c25 = nearest_delta(rows, "call", +0.25)
    p25 = nearest_delta(rows, "put", -0.25)
    if need_25 and (c25 is None or p25 is None):
        return None

    return {
        "expiration": expiration,
        "dte": dte,
        "dte_error": abs(dte - target_dte),
        "atm_call": ac,
        "atm_put": ap,
        "call25": c25,
        "put25": p25,
        "atm_iv": (ac["iv"] + ap["iv"]) / 2.0,
    }


def surface_from_rows(
    symbol: str,
    decision_date: str,
    merged_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    contracts = []
    for row in merged_rows:
        rec = normalize_contract(row, decision_date)
        if rec is not None:
            contracts.append(rec)

    by_exp = collections.defaultdict(list)
    for rec in contracts:
        by_exp[rec["expiration"]].append(rec)

    out = {
        "decision_date": decision_date,
        "symbol": symbol,
        "surface_ready": False,
        "surface_blockers": [],
        "merged_chain_rows": len(merged_rows),
        "normalized_contract_rows": len(contracts),
    }

    near_candidates = []
    for exp, rows in by_exp.items():
        rec = expiry_surface(exp, rows, TARGET_NEAR_DTE, True)
        if rec is not None:
            near_candidates.append(rec)

    if not near_candidates:
        out["surface_blockers"].append(
            "no_near_expiry_with_atm_and_25d_both_rights"
        )
        return out

    near_candidates.sort(key=lambda x: (x["dte_error"], x["expiration"]))
    near = near_candidates[0]

    far_candidates = []
    for exp, rows in by_exp.items():
        rec = expiry_surface(exp, rows, TARGET_FAR_DTE, False)
        if rec is not None and rec["dte"] > near["dte"]:
            far_candidates.append(rec)

    out.update({
        "near_expiration": near["expiration"],
        "near_dte": near["dte"],
        "near_dte_error": near["dte_error"],
        "atm_iv_30d": near["atm_iv"],
        "atm_call_delta_error_30d": near["atm_call"]["delta_error"],
        "atm_put_delta_error_30d": near["atm_put"]["delta_error"],
        "call_25d_delta_error_30d": near["call25"]["delta_error"],
        "put_25d_delta_error_30d": near["put25"]["delta_error"],
        "skew_25delta_iv_30d": near["put25"]["iv"] - near["call25"]["iv"],
    })

    if not far_candidates:
        out["surface_blockers"].append(
            "no_far_expiry_after_near_with_atm_both_rights"
        )
        return out

    far_candidates.sort(key=lambda x: (x["dte_error"], x["expiration"]))
    far = far_candidates[0]

    gap = far["dte"] - near["dte"]
    if gap <= 0:
        out["surface_blockers"].append("nonpositive_near_far_dte_gap")
        return out

    term_change = far["atm_iv"] - near["atm_iv"]

    out.update({
        "far_expiration": far["expiration"],
        "far_dte": far["dte"],
        "far_dte_error": far["dte_error"],
        "atm_iv_60d": far["atm_iv"],
        "atm_call_delta_error_60d": far["atm_call"]["delta_error"],
        "atm_put_delta_error_60d": far["atm_put"]["delta_error"],
        "term_iv_change_30d_to_60d": term_change,
        "term_dte_gap_days": gap,
        "atm_term_slope_annualized": term_change / (gap / 365.0),
        "surface_ready": True,
    })
    return out


def worker_symbol(
    repo_text: str,
    symbol: str,
    dates: list[str],
    partial_dir_text: str,
) -> dict[str, Any]:
    repo = Path(repo_text)
    partial_dir = Path(partial_dir_text)
    partial_dir.mkdir(parents=True, exist_ok=True)

    rows_path = partial_dir / f"{symbol}.jsonl"
    done_path = partial_dir / f"{symbol}.done.json"

    if done_path.is_file() and rows_path.is_file():
        try:
            done = read_json(done_path)
            if (
                done.get("runtime_version") == VERSION
                and done.get("symbol") == symbol
                and done.get("date_count") == len(dates)
                and done.get("first_date") == dates[0]
                and done.get("last_date") == dates[-1]
            ):
                return {
                    "symbol": symbol,
                    "status": "reused",
                    "row_count": done.get("row_count"),
                    "surface_ready_count": done.get("surface_ready_count"),
                    "failure_count": done.get("failure_count"),
                    "rows_path": str(rows_path),
                    "done_path": str(done_path),
                }
        except Exception:
            pass

    mod = import_producer(repo)
    merge_fn = getattr(mod, "merge_symbol")

    out_rows = []
    failures = []

    for i, day in enumerate(dates, 1):
        try:
            mod.DAY = day
            result = merge_fn(str(repo), symbol)
            merged = normalize_merge_result(result)
            surface = surface_from_rows(symbol, day, merged)
            out_rows.append(surface)
        except Exception:
            failures.append({
                "decision_date": day,
                "traceback": traceback.format_exc(),
            })
            out_rows.append({
                "decision_date": day,
                "symbol": symbol,
                "surface_ready": False,
                "surface_blockers": ["merge_symbol_failure"],
                "merged_chain_rows": None,
                "normalized_contract_rows": None,
            })

    tmp = rows_path.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for row in out_rows:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    os.replace(tmp, rows_path)

    done = {
        "runtime_version": VERSION,
        "symbol": symbol,
        "date_count": len(dates),
        "first_date": dates[0],
        "last_date": dates[-1],
        "row_count": len(out_rows),
        "surface_ready_count": sum(1 for x in out_rows if x.get("surface_ready")),
        "failure_count": len(failures),
        "failures": failures[:20],
    }
    write_json(done_path, done)

    return {
        "symbol": symbol,
        "status": "built",
        "row_count": len(out_rows),
        "surface_ready_count": done["surface_ready_count"],
        "failure_count": len(failures),
        "rows_path": str(rows_path),
        "done_path": str(done_path),
    }


def dist(values: list[float]) -> dict[str, Any]:
    xs = sorted(x for x in values if x is not None and math.isfinite(x))
    if not xs:
        return {"count": 0, "min": None, "median": None, "p95": None, "max": None}

    def q(p):
        if len(xs) == 1:
            return xs[0]
        idx = p * (len(xs) - 1)
        lo = math.floor(idx)
        hi = math.ceil(idx)
        if lo == hi:
            return xs[lo]
        w = idx - lo
        return xs[lo] * (1 - w) + xs[hi] * w

    return {
        "count": len(xs),
        "min": xs[0],
        "median": q(0.50),
        "p95": q(0.95),
        "max": xs[-1],
    }


def aggregate(
    partial_dir: Path,
    symbols: list[str],
    dates: list[str],
    output_path: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    total_rows = 0
    ready_rows = 0
    blocker_counts = collections.Counter()
    dates_with_ready = collections.Counter()
    symbols_with_ready = collections.Counter()
    merge_failures = 0

    near_err = []
    far_err = []
    c25_err = []
    p25_err = []

    tmp = output_path.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as out:
        for symbol in symbols:
            path = partial_dir / f"{symbol}.jsonl"
            if not path.is_file():
                raise RuntimeError(f"missing partial rows for {symbol}: {path}")
            for row in iter_jsonl(path):
                total_rows += 1
                out.write(json.dumps(row, sort_keys=True) + "\n")

                if row.get("surface_ready"):
                    ready_rows += 1
                    dates_with_ready[row["decision_date"]] += 1
                    symbols_with_ready[row["symbol"]] += 1

                blockers = row.get("surface_blockers") or []
                blocker_counts.update(blockers)
                if "merge_symbol_failure" in blockers:
                    merge_failures += 1

                for key, bucket in (
                    ("near_dte_error", near_err),
                    ("far_dte_error", far_err),
                    ("call_25d_delta_error_30d", c25_err),
                    ("put_25d_delta_error_30d", p25_err),
                ):
                    x = finite_float(row.get(key))
                    if x is not None:
                        bucket.append(x)

    os.replace(tmp, output_path)

    expected_rows = len(symbols) * len(dates)
    if total_rows != expected_rows:
        raise RuntimeError(
            f"panel row count {total_rows} != expected {expected_rows}"
        )

    coverage = {
        "expected_panel_rows": expected_rows,
        "panel_rows": total_rows,
        "surface_ready_rows": ready_rows,
        "surface_ready_fraction": ready_rows / total_rows if total_rows else 0.0,
        "merge_failure_rows": merge_failures,
        "blocker_counts": dict(blocker_counts),
        "date_count": len(dates),
        "symbol_count": len(symbols),
        "dates_with_any_surface_ready": len(dates_with_ready),
        "symbols_with_any_surface_ready": len(symbols_with_ready),
        "ready_symbols_per_date": {
            "min": min(dates_with_ready.values()) if dates_with_ready else 0,
            "median": (
                sorted(dates_with_ready.values())[len(dates_with_ready) // 2]
                if dates_with_ready else 0
            ),
            "max": max(dates_with_ready.values()) if dates_with_ready else 0,
        },
    }

    quality = {
        "near_dte_error": dist(near_err),
        "far_dte_error": dist(far_err),
        "call_25d_delta_error_30d": dist(c25_err),
        "put_25d_delta_error_30d": dist(p25_err),
    }

    return coverage, quality


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workers = max(1, min(8, args.workers))

    required = {
        "source": repo / SOURCE_REL,
        "current_chain": repo / CURRENT_CHAIN_REL,
        "authority": repo / AUTHORITY_REL,
        "v192_summary": repo / V192_SUMMARY_REL,
        "v193_summary": repo / V193_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if label == "authority":
            if not path.is_dir():
                raise RuntimeError(f"missing {label}: {path}")
        elif not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v192 = read_json(required["v192_summary"])
    if (
        v192.get("decision")
        != "DATE_PARAMETERIZED_STANDALONE_CHAIN_LOADER_PARITY_PILOT_PROVEN"
    ):
        raise RuntimeError("v1.0.192 standalone loader parity is not proven")

    v193 = read_json(required["v193_summary"])
    if (
        v193.get("decision")
        != "PHYSICAL_SURFACE_OBSERVATION_MATERIALIZER_PROVEN"
    ):
        raise RuntimeError("v1.0.193 physical surface materializer is not proven")

    symbols = current_chain_symbols(required["current_chain"])
    dates, date_discovery = discover_dates(required["authority"], symbols)

    print("--- date-range historical physical surface panel v1.0.195 ---")
    print("standalone loader parity:     PROVEN v1.0.192")
    print("surface materializer:         PROVEN v1.0.193")
    print("Search Request:               NOT USED")
    print("Opportunity restriction:      NOT USED")
    print("Strategy Family Eligibility: NOT USED")
    print("full chain persistence:       NO")
    print("calendar discovery:           schema-first authority scan")
    print("symbol filename matching:     NOT USED")
    print(f"authority symbols attempted:  {len(symbols)}")
    print(f"historical dates discovered:  {len(dates)}")
    print(f"first date:                   {dates[0]}")
    print(f"last date:                    {dates[-1]}")
    print(f"symbol workers:               {workers}")
    print("resume checkpoints:           per symbol")
    print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)
    partial_dir = out_dir / "_symbol_surface_rows"
    partial_dir.mkdir(parents=True, exist_ok=True)

    print("--- streaming symbol/date panel materialization ---")
    results = []

    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
        futures = {
            ex.submit(
                worker_symbol,
                str(repo),
                symbol,
                dates,
                str(partial_dir),
            ): symbol
            for symbol in symbols
        }

        done = 0
        for fut in concurrent.futures.as_completed(futures):
            symbol = futures[fut]
            try:
                rec = fut.result()
            except Exception:
                rec = {
                    "symbol": symbol,
                    "status": "worker_failure",
                    "row_count": None,
                    "surface_ready_count": None,
                    "failure_count": None,
                    "traceback": traceback.format_exc(),
                }
            results.append(rec)
            done += 1

            if (
                rec.get("status") == "worker_failure"
                or (rec.get("failure_count") or 0) > 0
            ):
                print(
                    f"{done}/{len(symbols)} {symbol}: "
                    f"status={rec.get('status')} "
                    f"failures={rec.get('failure_count')}"
                )
            elif done % 10 == 0 or done == len(symbols):
                print(
                    f"{done}/{len(symbols)} symbols complete; "
                    f"latest={symbol} status={rec.get('status')} "
                    f"surface_ready={rec.get('surface_ready_count')}"
                )

    worker_failures = [
        x for x in results if x.get("status") == "worker_failure"
    ]

    if worker_failures:
        raise RuntimeError(
            f"{len(worker_failures)} symbol workers failed before panel aggregation; "
            f"sample={worker_failures[:3]}"
        )

    panel_path = out_dir / "historical_physical_surface_panel_v1195.jsonl"
    coverage, quality = aggregate(
        partial_dir,
        symbols,
        dates,
        panel_path,
    )

    print()
    print("--- panel compact ---")
    print(f"panel rows:                   {coverage['panel_rows']}")
    print(f"surface-ready rows:           {coverage['surface_ready_rows']}")
    print(f"surface-ready fraction:       {coverage['surface_ready_fraction']:.6f}")
    print(f"merge failure rows:           {coverage['merge_failure_rows']}")
    print(f"dates with ready surface:     {coverage['dates_with_any_surface_ready']}")
    print(f"symbols with ready surface:   {coverage['symbols_with_any_surface_ready']}")
    print(f"ready symbols/date min:       {coverage['ready_symbols_per_date']['min']}")
    print(f"ready symbols/date median:    {coverage['ready_symbols_per_date']['median']}")
    print(f"ready symbols/date max:       {coverage['ready_symbols_per_date']['max']}")
    print(
        "near DTE error med/p95:       "
        f"{quality['near_dte_error']['median']} / "
        f"{quality['near_dte_error']['p95']}"
    )
    print(
        "far DTE error med/p95:        "
        f"{quality['far_dte_error']['median']} / "
        f"{quality['far_dte_error']['p95']}"
    )
    print(
        "call25 delta err med/p95:     "
        f"{quality['call_25d_delta_error_30d']['median']} / "
        f"{quality['call_25d_delta_error_30d']['p95']}"
    )
    print(
        "put25 delta err med/p95:      "
        f"{quality['put_25d_delta_error_30d']['median']} / "
        f"{quality['put_25d_delta_error_30d']['p95']}"
    )
    print()

    blockers = []
    warnings = []

    if coverage["merge_failure_rows"] != 0:
        blockers.append(
            f"historical_panel_merge_failures:{coverage['merge_failure_rows']}"
        )

    if coverage["surface_ready_rows"] <= 0:
        blockers.append("historical_panel_has_zero_surface_ready_rows")

    if coverage["dates_with_any_surface_ready"] < 100:
        blockers.append(
            "historical_panel_has_fewer_than_100_dates_with_surface"
        )

    if coverage["symbols_with_any_surface_ready"] < 100:
        blockers.append(
            "historical_panel_has_fewer_than_100_symbols_with_surface"
        )

    # The materializer intentionally does not hard-filter quality. Flag only.
    if (
        quality["far_dte_error"]["p95"] is not None
        and quality["far_dte_error"]["p95"] > 60
    ):
        warnings.append(
            "far_dte_error_p95_above_60_days;"
            "retain_as_quality_feature_and_test_threshold_sensitivity"
        )

    if (
        quality["call_25d_delta_error_30d"]["p95"] is not None
        and quality["call_25d_delta_error_30d"]["p95"] > 0.10
    ):
        warnings.append(
            "call_25d_delta_error_p95_above_0.10"
        )

    if (
        quality["put_25d_delta_error_30d"]["p95"] is not None
        and quality["put_25d_delta_error_30d"]["p95"] > 0.10
    ):
        warnings.append(
            "put_25d_delta_error_p95_above_0.10"
        )

    ready = not blockers

    if ready:
        decision = "DATE_RANGE_HISTORICAL_PHYSICAL_SURFACE_PANEL_PROVEN"
        next_gate = "BUILD_FORWARD_PHYSICAL_SURFACE_TARGETS_AND_COVERAGE"
    else:
        decision = "DATE_RANGE_HISTORICAL_PHYSICAL_SURFACE_PANEL_BLOCKED"
        next_gate = "RECONCILE_ONLY_EXACT_PANEL_COVERAGE_OR_MERGE_BLOCKER"

    evidence = {
        "artifact_type": "signalforge_date_range_historical_physical_surface_panel_evidence",
        "runtime_version": VERSION,
        "date_discovery": date_discovery,
        "symbol_count": len(symbols),
        "symbols": symbols,
        "date_count": len(dates),
        "dates": dates,
        "worker_results": sorted(results, key=lambda x: x["symbol"]),
        "coverage": coverage,
        "quality": quality,
        "panel_path": str(panel_path),
        "partial_dir": str(partial_dir),
        "search_request_used": False,
        "opportunity_population_restriction_used": False,
        "strategy_family_eligibility_used": False,
        "full_chain_persistence_used": False,
    }
    evidence_path = out_dir / "historical_physical_surface_panel_evidence_v1195.json"
    write_json(evidence_path, evidence)

    contract = {
        "artifact_type": "signalforge_date_range_historical_physical_surface_panel_contract",
        "runtime_version": VERSION,
        "loader_authority": "v1.0.192 exact current parity",
        "surface_definition_authority": "v1.0.193",
        "calendar_source": "physical normalized option authority",
        "calendar_discovery_method": (
            "schema-first observation-date column projection; no symbol filename inference"
        ),
        "v1194_calendar_filename_heuristic_superseded": True,
        "panel_grain": "symbol_date",
        "full_chain_persistence_allowed": False,
        "resume_unit": "symbol",
        "search_request_allowed": False,
        "opportunity_population_restriction_allowed": False,
        "historical_expected_symbol_count_forced": False,
        "strategy_family_eligibility_allowed": False,
        "quality_threshold_filtering_allowed": False,
        "quality_errors_must_be_retained": True,
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "historical_physical_surface_panel_contract_v1195.json"
    write_json(contract_path, contract)

    summary = {
        "artifact_type": "signalforge_date_range_historical_physical_surface_panel_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "date_count": len(dates),
        "first_date": dates[0],
        "last_date": dates[-1],
        "symbol_count": len(symbols),
        "panel_rows": coverage["panel_rows"],
        "surface_ready_rows": coverage["surface_ready_rows"],
        "surface_ready_fraction": coverage["surface_ready_fraction"],
        "dates_with_surface": coverage["dates_with_any_surface_ready"],
        "symbols_with_surface": coverage["symbols_with_any_surface_ready"],
        "ready_symbols_per_date": coverage["ready_symbols_per_date"],
        "merge_failure_rows": coverage["merge_failure_rows"],
        "near_dte_error": quality["near_dte_error"],
        "far_dte_error": quality["far_dte_error"],
        "call_25d_delta_error": quality["call_25d_delta_error_30d"],
        "put_25d_delta_error": quality["put_25d_delta_error_30d"],
        "panel_path": str(panel_path),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }
    summary_path = out_dir / "historical_physical_surface_panel_summary_v1195.json"
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"date_count:                   {summary['date_count']}")
    print(f"first_date:                   {summary['first_date']}")
    print(f"last_date:                    {summary['last_date']}")
    print(f"symbol_count:                 {summary['symbol_count']}")
    print(f"panel_rows:                   {summary['panel_rows']}")
    print(f"surface_ready_rows:           {summary['surface_ready_rows']}")
    print(f"surface_ready_fraction:       {summary['surface_ready_fraction']:.6f}")
    print(f"dates_with_surface:           {summary['dates_with_surface']}")
    print(f"symbols_with_surface:         {summary['symbols_with_surface']}")
    print(f"ready_symbols_per_date:       {summary['ready_symbols_per_date']}")
    print(f"merge_failure_rows:           {summary['merge_failure_rows']}")
    print(
        "near_dte_error_med_p95:       "
        f"{summary['near_dte_error']['median']} / "
        f"{summary['near_dte_error']['p95']}"
    )
    print(
        "far_dte_error_med_p95:        "
        f"{summary['far_dte_error']['median']} / "
        f"{summary['far_dte_error']['p95']}"
    )
    print(
        "call25_delta_error_med_p95:   "
        f"{summary['call_25d_delta_error']['median']} / "
        f"{summary['call_25d_delta_error']['p95']}"
    )
    print(
        "put25_delta_error_med_p95:    "
        f"{summary['put_25d_delta_error']['median']} / "
        f"{summary['put_25d_delta_error']['p95']}"
    )
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"panel:                        {panel_path}")
    print(f"evidence:                     {evidence_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
