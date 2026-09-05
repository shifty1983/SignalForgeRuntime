
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import json
import math
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.212"

INDEX_DB_REL = Path(
    "artifacts/expectancy_quote_history_index_v1534/"
    "signalforge_option_history_index_v1534.sqlite"
)
CALENDAR_REL = Path(
    "artifacts/current_run/04_located_historical_quote_index_inspector_v1211/"
    "historical_option_observation_calendar_v1211.json"
)
V1211_SUMMARY_REL = Path(
    "artifacts/current_run/04_located_historical_quote_index_inspector_v1211/"
    "located_historical_quote_index_inspector_summary_v1211.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_physical_surface_panel_v1212"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

NEAR_TARGET_DTE = 30
FAR_TARGET_DTE = 60

ALIASES = {
    "quote_date": [
        "quote_date", "date", "as_of", "decision_date",
        "observation_date", "trade_date",
    ],
    "symbol": [
        "symbol", "ticker", "underlying_symbol", "underlying",
    ],
    "expiration": [
        "expiration", "expiry", "expiration_date", "expiry_date",
    ],
    "option_type": [
        "option_type", "right", "put_call", "call_put", "type",
    ],
    "delta": [
        "delta", "option_delta",
    ],
    "iv": [
        "implied_volatility", "implied_vol", "iv",
        "mark_iv", "mid_iv",
    ],
    "bid": [
        "bid", "bid_price",
    ],
    "ask": [
        "ask", "ask_price",
    ],
    "strike": [
        "strike", "strike_price",
    ],
    "source_path": [
        "source_path", "path", "file_path", "quote_path",
        "source_file", "file",
    ],
}

REQUIRED_DIRECT_FIELDS = {
    "quote_date",
    "symbol",
    "expiration",
    "option_type",
    "delta",
    "iv",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def nk(value: Any) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        "_",
        str(value).strip().lower(),
    ).strip("_")


def qident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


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

    candidates = [s[:10], s]
    for cand in candidates:
        try:
            return dt.date.fromisoformat(cand)
        except Exception:
            pass

    m = re.search(r"(20\d{2})[-_/]?(\d{2})[-_/]?(\d{2})", s)
    if m:
        try:
            return dt.date(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
            )
        except Exception:
            return None

    return None


def normalize_option_type(v: Any) -> str | None:
    s = str(v).strip().lower() if v is not None else ""
    if s in {"c", "call", "calls"}:
        return "call"
    if s in {"p", "put", "puts"}:
        return "put"
    return None


def sqlite_readonly(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(
        f"PRAGMA table_info({qident(table)})"
    ).fetchall()
    return [row["name"] for row in rows]


def bind_fields(columns: list[str]) -> dict[str, str | None]:
    normalized = collections.defaultdict(list)
    for col in columns:
        normalized[nk(col)].append(col)

    bindings = {}

    for field, aliases in ALIASES.items():
        found = None
        for alias in aliases:
            hits = normalized.get(nk(alias), [])
            if hits:
                found = hits[0]
                break
        bindings[field] = found

    return bindings


def nearest_contract(
    contracts: list[dict[str, Any]],
    option_type: str,
    target_delta: float,
) -> dict[str, Any] | None:
    candidates = [
        c for c in contracts
        if c["option_type"] == option_type
        and c["delta"] is not None
        and c["iv"] is not None
        and c["iv"] >= 0
    ]
    if not candidates:
        return None

    return min(
        candidates,
        key=lambda c: (
            abs(c["delta"] - target_delta),
            c.get("spread_fraction", float("inf")),
            abs(c.get("strike") or 0.0),
        ),
    )


def expiry_atm(
    contracts: list[dict[str, Any]],
) -> dict[str, Any]:
    call = nearest_contract(
        contracts,
        "call",
        +0.50,
    )
    put = nearest_contract(
        contracts,
        "put",
        -0.50,
    )

    values = [
        c["iv"]
        for c in (call, put)
        if c is not None and c["iv"] is not None
    ]

    atm_iv = (
        sum(values) / len(values)
        if values
        else None
    )

    return {
        "atm_iv": atm_iv,
        "call": call,
        "put": put,
    }


def surface_for_group(
    quote_date: dt.date,
    symbol: str,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    by_expiry: dict[dt.date, list[dict[str, Any]]] = collections.defaultdict(list)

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
    dtes = {
        expiry: (expiry - quote_date).days
        for expiry in expiries
    }

    near_expiry = min(
        expiries,
        key=lambda e: (
            abs(dtes[e] - NEAR_TARGET_DTE),
            dtes[e],
        ),
    )
    near_dte = dtes[near_expiry]

    far_candidates = [
        expiry for expiry in expiries
        if dtes[expiry] > near_dte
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

    near_contracts = by_expiry[near_expiry]
    near_atm = expiry_atm(near_contracts)

    call25 = nearest_contract(
        near_contracts,
        "call",
        +0.25,
    )
    put25 = nearest_contract(
        near_contracts,
        "put",
        -0.25,
    )

    skew = (
        put25["iv"] - call25["iv"]
        if put25 is not None
        and call25 is not None
        and put25["iv"] is not None
        and call25["iv"] is not None
        else None
    )

    far_atm = None
    far_dte = None
    term_slope = None

    if far_expiry is not None:
        far_dte = dtes[far_expiry]
        far_atm = expiry_atm(
            by_expiry[far_expiry]
        )

        if (
            near_atm["atm_iv"] is not None
            and far_atm["atm_iv"] is not None
            and far_dte > near_dte
        ):
            term_slope = (
                far_atm["atm_iv"] - near_atm["atm_iv"]
            ) / (
                (far_dte - near_dte) / 365.0
            )

    blockers = []
    if near_atm["atm_iv"] is None:
        blockers.append("near_atm_iv_missing")
    if skew is None:
        blockers.append("near_25delta_skew_missing")
    if far_expiry is None:
        blockers.append("far_expiry_missing")
    elif far_atm is None or far_atm["atm_iv"] is None:
        blockers.append("far_atm_iv_missing")
    if term_slope is None:
        blockers.append("term_slope_missing")

    ready = not blockers

    def contract_quality(c: dict[str, Any] | None, target: float):
        if c is None:
            return {
                "delta": None,
                "delta_error": None,
                "iv": None,
                "bid": None,
                "ask": None,
                "spread_fraction": None,
                "strike": None,
            }
        return {
            "delta": c["delta"],
            "delta_error": abs(
                c["delta"] - target
            ),
            "iv": c["iv"],
            "bid": c.get("bid"),
            "ask": c.get("ask"),
            "spread_fraction": c.get(
                "spread_fraction"
            ),
            "strike": c.get("strike"),
        }

    return {
        "quote_date": quote_date.isoformat(),
        "symbol": symbol,
        "surface_ready": ready,
        "blocker": (
            None if ready else ";".join(blockers)
        ),
        "near_expiration": near_expiry.isoformat(),
        "near_dte": near_dte,
        "near_dte_error": abs(
            near_dte - NEAR_TARGET_DTE
        ),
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
        "atm_iv_30d": near_atm["atm_iv"],
        "skew_25delta": skew,
        "atm_term_slope": term_slope,
        "near_call_50d": contract_quality(
            near_atm["call"],
            +0.50,
        ),
        "near_put_50d": contract_quality(
            near_atm["put"],
            -0.50,
        ),
        "near_call_25d": contract_quality(
            call25,
            +0.25,
        ),
        "near_put_25d": contract_quality(
            put25,
            -0.25,
        ),
        "far_call_50d": contract_quality(
            far_atm["call"] if far_atm else None,
            +0.50,
        ),
        "far_put_50d": contract_quality(
            far_atm["put"] if far_atm else None,
            -0.50,
        ),
        "contract_row_count": len(rows),
        "expiry_count": len(expiries),
    }


def percentile(values: list[float], q: float) -> float | None:
    values = sorted(
        x for x in values
        if x is not None and math.isfinite(float(x))
    )
    if not values:
        return None

    if len(values) == 1:
        return float(values[0])

    pos = (len(values) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))

    if lo == hi:
        return float(values[lo])

    frac = pos - lo
    return float(
        values[lo] * (1 - frac)
        + values[hi] * frac
    )


def csv_flat_row(row: dict[str, Any]) -> dict[str, Any]:
    out = {
        "quote_date": row.get("quote_date"),
        "symbol": row.get("symbol"),
        "surface_ready": row.get("surface_ready"),
        "blocker": row.get("blocker"),
        "near_expiration": row.get("near_expiration"),
        "near_dte": row.get("near_dte"),
        "near_dte_error": row.get("near_dte_error"),
        "far_expiration": row.get("far_expiration"),
        "far_dte": row.get("far_dte"),
        "far_dte_error": row.get("far_dte_error"),
        "atm_iv_30d": row.get("atm_iv_30d"),
        "skew_25delta": row.get("skew_25delta"),
        "atm_term_slope": row.get("atm_term_slope"),
        "contract_row_count": row.get("contract_row_count"),
        "expiry_count": row.get("expiry_count"),
    }

    for label in (
        "near_call_50d",
        "near_put_50d",
        "near_call_25d",
        "near_put_25d",
        "far_call_50d",
        "far_put_50d",
    ):
        q = row.get(label) or {}
        for key in (
            "delta",
            "delta_error",
            "iv",
            "bid",
            "ask",
            "spread_fraction",
            "strike",
        ):
            out[f"{label}_{key}"] = q.get(key)

    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "db": repo / INDEX_DB_REL,
        "calendar": repo / CALENDAR_REL,
        "v1211_summary": repo / V1211_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(
                f"missing required {label}: {path}"
            )

    workflow = read_json(required["workflow"])
    if (
        workflow.get("active_next_stage_id")
        != "04j_structure_valuation"
    ):
        raise RuntimeError(
            "workflow/current active stage is not 04j"
        )

    free_gib = (
        shutil.disk_usage(repo).free / (1024**3)
    )
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1211 = read_json(required["v1211_summary"])
    if (
        s1211.get("decision")
        != "LOCATED_HISTORICAL_QUOTE_INDEX_CALENDAR_PROVEN"
    ):
        raise RuntimeError(
            "v1.0.211 historical calendar is not proven"
        )

    calendar_payload = read_json(required["calendar"])
    calendar_dates = set(
        calendar_payload.get("dates") or []
    )

    if len(calendar_dates) != 1285:
        raise RuntimeError(
            f"calendar date count changed: "
            f"{len(calendar_dates)} != 1285"
        )

    conn = sqlite_readonly(required["db"])

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        tables = [
            row["name"]
            for row in conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='table'
                  AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            )
        ]

        if tables != ["quotes"]:
            raise RuntimeError(
                f"expected only quotes table; got {tables}"
            )

        columns = table_columns(
            conn,
            "quotes",
        )
        bindings = bind_fields(columns)

        missing_direct = sorted(
            field
            for field in REQUIRED_DIRECT_FIELDS
            if not bindings.get(field)
        )

        print("--- historical physical surface panel v1.0.212 ---")
        print(f"SQLite:                       {required['db']}")
        print(f"calendar dates:               {len(calendar_dates)}")
        print(f"quotes columns:               {columns}")
        print(f"field bindings:               {bindings}")
        print(f"missing direct fields:        {missing_direct}")
        print("full chain persistence:       NO")
        print("surface rows:                 STREAMED")
        print("Opportunity restriction:      NO")
        print("Search Request restriction:   NO")
        print()

        # If direct surface materialization is not physically authorized by
        # the SQLite schema, stop here with exact evidence rather than inventing
        # a source binding.
        if missing_direct:
            source_candidates = {
                field: bindings.get(field)
                for field in (
                    "source_path",
                    "bid",
                    "ask",
                    "strike",
                )
            }

            evidence = {
                "artifact_type": (
                    "signalforge_historical_physical_surface_panel_schema_block"
                ),
                "runtime_version": VERSION,
                "sqlite_columns": columns,
                "field_bindings": bindings,
                "missing_direct_fields": missing_direct,
                "source_candidates": source_candidates,
            }
            evidence_path = (
                out_dir / "historical_physical_surface_panel_schema_block_v1212.json"
            )
            write_json(
                evidence_path,
                evidence,
            )

            summary = {
                "artifact_type": (
                    "signalforge_historical_physical_surface_panel_summary"
                ),
                "runtime_version": VERSION,
                "is_ready": False,
                "decision": "HISTORICAL_SURFACE_DIRECT_SQLITE_BINDING_BLOCKED",
                "missing_direct_fields": missing_direct,
                "sqlite_columns": columns,
                "field_bindings": bindings,
                "next_gate": (
                    "RESOLVE_LOCATED_INDEX_TO_HISTORICAL_QUOTE_SHARDS"
                    if bindings.get("source_path")
                    else "INSPECT_ONLY_QUOTES_TABLE_ROW_SHAPE_AND_MANIFEST_SOURCE_BINDING"
                ),
                "blocker_count": 1,
                "blockers": [
                    "direct_sqlite_surface_fields_missing:"
                    + ",".join(missing_direct)
                ],
                "warning_count": 0,
                "warnings": [],
                "evidence": str(evidence_path),
            }
            summary_path = (
                out_dir / "historical_physical_surface_panel_summary_v1212.json"
            )
            write_json(summary_path, summary)

            print("--- compact result ---")
            print("is_ready:                     False")
            print(
                "decision:                     "
                "HISTORICAL_SURFACE_DIRECT_SQLITE_BINDING_BLOCKED"
            )
            print(f"missing_direct_fields:        {missing_direct}")
            print(f"field_bindings:               {bindings}")
            print(
                f"next_gate:                    "
                f"{summary['next_gate']}"
            )
            print(f"evidence:                     {evidence_path}")
            print(f"summary:                      {summary_path}")
            return 0

        selected_fields = [
            bindings["quote_date"],
            bindings["symbol"],
            bindings["expiration"],
            bindings["option_type"],
            bindings["delta"],
            bindings["iv"],
        ]

        optional_names = []
        for field in ("bid", "ask", "strike"):
            col = bindings.get(field)
            if col and col not in selected_fields:
                optional_names.append(col)

        selected_fields.extend(optional_names)

        select_sql = ", ".join(
            qident(x) for x in selected_fields
        )

        sql = (
            f"SELECT {select_sql} "
            f"FROM {qident('quotes')} "
            f"ORDER BY {qident(bindings['quote_date'])}, "
            f"{qident(bindings['symbol'])}, "
            f"{qident(bindings['expiration'])}"
        )

        jsonl_path = (
            out_dir / "historical_physical_surface_panel_v1212.jsonl"
        )
        csv_path = (
            out_dir / "historical_physical_surface_panel_v1212.csv"
        )

        summary_counts = collections.Counter()
        blocker_counts = collections.Counter()
        date_counts = collections.Counter()
        symbols = set()

        near_dte_errors = []
        far_dte_errors = []
        call25_delta_errors = []
        put25_delta_errors = []

        group_key = None
        group_rows = []
        processed_quote_rows = 0
        panel_rows = 0
        ready_rows = 0

        csv_file = csv_path.open(
            "w",
            encoding="utf-8",
            newline="",
        )
        jsonl_file = jsonl_path.open(
            "w",
            encoding="utf-8",
        )
        csv_writer = None

        def emit_group():
            nonlocal panel_rows, ready_rows, csv_writer
            if not group_rows or group_key is None:
                return

            quote_date_text, symbol = group_key
            if quote_date_text not in calendar_dates:
                return

            qd = parse_date(quote_date_text)
            if qd is None:
                return

            surface = surface_for_group(
                qd,
                symbol,
                group_rows,
            )

            panel_rows += 1
            symbols.add(symbol)
            date_counts[quote_date_text] += 1

            if surface["surface_ready"]:
                ready_rows += 1
            else:
                blocker_counts[
                    surface.get("blocker") or "unknown"
                ] += 1

            if surface.get("near_dte_error") is not None:
                near_dte_errors.append(
                    float(surface["near_dte_error"])
                )
            if surface.get("far_dte_error") is not None:
                far_dte_errors.append(
                    float(surface["far_dte_error"])
                )

            for label, collection in (
                ("near_call_25d", call25_delta_errors),
                ("near_put_25d", put25_delta_errors),
            ):
                rec = surface.get(label) or {}
                err = rec.get("delta_error")
                if err is not None:
                    collection.append(float(err))

            jsonl_file.write(
                json.dumps(
                    surface,
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )

            flat = csv_flat_row(surface)
            if csv_writer is None:
                csv_writer = csv.DictWriter(
                    csv_file,
                    fieldnames=list(flat.keys()),
                )
                csv_writer.writeheader()
            csv_writer.writerow(flat)

        cursor = conn.execute(sql)

        for row in cursor:
            processed_quote_rows += 1

            quote_date = str(
                row[bindings["quote_date"]]
            )
            symbol = str(
                row[bindings["symbol"]]
            ).upper().strip()

            key = (quote_date, symbol)

            if group_key is not None and key != group_key:
                emit_group()
                group_rows = []

            group_key = key

            expiration = parse_date(
                row[bindings["expiration"]]
            )
            option_type = normalize_option_type(
                row[bindings["option_type"]]
            )
            delta = finite(
                row[bindings["delta"]]
            )
            iv = finite(
                row[bindings["iv"]]
            )

            bid = (
                finite(row[bindings["bid"]])
                if bindings.get("bid")
                else None
            )
            ask = (
                finite(row[bindings["ask"]])
                if bindings.get("ask")
                else None
            )
            strike = (
                finite(row[bindings["strike"]])
                if bindings.get("strike")
                else None
            )

            spread_fraction = None
            if (
                bid is not None
                and ask is not None
                and ask >= bid
                and (ask + bid) > 0
            ):
                mid = (bid + ask) / 2.0
                if mid > 0:
                    spread_fraction = (
                        ask - bid
                    ) / mid

            group_rows.append({
                "expiration": expiration,
                "option_type": option_type,
                "delta": delta,
                "iv": iv,
                "bid": bid,
                "ask": ask,
                "strike": strike,
                "spread_fraction": spread_fraction,
            })

            if processed_quote_rows % 250000 == 0:
                print(
                    f"quotes={processed_quote_rows:,} "
                    f"panel_rows={panel_rows:,} "
                    f"ready={ready_rows:,}",
                    flush=True,
                )

        emit_group()

        csv_file.close()
        jsonl_file.close()

        calendar_dates_with_rows = set(date_counts)
        calendar_missing = sorted(
            calendar_dates - calendar_dates_with_rows
        )

        ready_fraction = (
            ready_rows / panel_rows
            if panel_rows
            else 0.0
        )

        blockers = []
        warnings = []

        if panel_rows == 0:
            blockers.append("zero_surface_panel_rows")

        if ready_rows == 0:
            blockers.append("zero_surface_ready_rows")

        if len(calendar_dates_with_rows) < 1000:
            blockers.append(
                "historical_surface_panel_date_coverage_below_1000:"
                + str(len(calendar_dates_with_rows))
            )

        if "2026-07-10" not in calendar_dates_with_rows:
            blockers.append(
                "historical_surface_panel_missing_2026_07_10"
            )

        if calendar_missing:
            warnings.append(
                "calendar_dates_without_surface_rows:"
                + str(len(calendar_missing))
            )

        if ready_fraction < 0.50:
            blockers.append(
                "surface_ready_fraction_below_0_50:"
                + str(ready_fraction)
            )
        elif ready_fraction < 0.80:
            warnings.append(
                "surface_ready_fraction_below_0_80:"
                + str(ready_fraction)
            )

        ready = not blockers

        if ready:
            decision = (
                "HISTORICAL_PHYSICAL_SURFACE_PANEL_PROVEN"
            )
            next_gate = (
                "BUILD_FORWARD_PHYSICAL_SURFACE_TARGETS_AND_COVERAGE"
            )
        else:
            decision = (
                "HISTORICAL_PHYSICAL_SURFACE_PANEL_BLOCKED"
            )
            next_gate = (
                "RECONCILE_ONLY_SURFACE_QUALITY_OR_MISSING_COORDINATES"
            )

        summary = {
            "artifact_type": (
                "signalforge_historical_physical_surface_panel_summary"
            ),
            "runtime_version": VERSION,
            "is_ready": ready,
            "decision": decision,
            "source_sqlite": str(required["db"]),
            "source_table": "quotes",
            "field_bindings": bindings,
            "processed_quote_rows": processed_quote_rows,
            "panel_row_count": panel_rows,
            "surface_ready_row_count": ready_rows,
            "surface_ready_fraction": ready_fraction,
            "symbol_count": len(symbols),
            "calendar_source_date_count": len(calendar_dates),
            "panel_date_count": len(calendar_dates_with_rows),
            "calendar_missing_date_count": len(calendar_missing),
            "calendar_missing_dates_sample": calendar_missing[:50],
            "blocker_counts": dict(blocker_counts),
            "near_dte_error_median": percentile(
                near_dte_errors,
                0.50,
            ),
            "near_dte_error_p95": percentile(
                near_dte_errors,
                0.95,
            ),
            "far_dte_error_median": percentile(
                far_dte_errors,
                0.50,
            ),
            "far_dte_error_p95": percentile(
                far_dte_errors,
                0.95,
            ),
            "call_25d_delta_error_median": percentile(
                call25_delta_errors,
                0.50,
            ),
            "call_25d_delta_error_p95": percentile(
                call25_delta_errors,
                0.95,
            ),
            "put_25d_delta_error_median": percentile(
                put25_delta_errors,
                0.50,
            ),
            "put_25d_delta_error_p95": percentile(
                put25_delta_errors,
                0.95,
            ),
            "warning_count": len(warnings),
            "warnings": warnings,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "jsonl": str(jsonl_path),
            "csv": str(csv_path),
            "next_gate": next_gate,
        }
        summary_path = (
            out_dir / "historical_physical_surface_panel_summary_v1212.json"
        )
        write_json(
            summary_path,
            summary,
        )

        contract = {
            "artifact_type": (
                "signalforge_historical_physical_surface_panel_contract"
            ),
            "runtime_version": VERSION,
            "near_target_dte": NEAR_TARGET_DTE,
            "far_target_dte": FAR_TARGET_DTE,
            "atm_definition": (
                "mean IV of nearest +0.50 delta call and "
                "nearest -0.50 delta put at selected expiry"
            ),
            "skew_definition": (
                "nearest -0.25 delta put IV minus nearest "
                "+0.25 delta call IV at near expiry"
            ),
            "term_slope_definition": (
                "(far ATM IV - near ATM IV) / "
                "((far DTE-near DTE)/365)"
            ),
            "quality_fields_retained": True,
            "hard_quality_filter_used": False,
            "search_request_restriction_used": False,
            "opportunity_restriction_used": False,
            "strategy_family_eligibility_used": False,
            "decision": decision,
            "next_gate": next_gate,
        }
        contract_path = (
            out_dir / "historical_physical_surface_panel_contract_v1212.json"
        )
        write_json(
            contract_path,
            contract,
        )

        print()
        print("--- compact result ---")
        print(f"is_ready:                     {ready}")
        print(f"decision:                     {decision}")
        print(f"processed_quote_rows:         {processed_quote_rows}")
        print(f"panel_rows:                   {panel_rows}")
        print(f"surface_ready_rows:           {ready_rows}")
        print(f"surface_ready_fraction:       {ready_fraction:.6f}")
        print(f"symbol_count:                 {len(symbols)}")
        print(
            f"calendar_source_dates:        "
            f"{len(calendar_dates)}"
        )
        print(
            f"panel_dates:                  "
            f"{len(calendar_dates_with_rows)}"
        )
        print(
            f"calendar_missing_dates:       "
            f"{len(calendar_missing)}"
        )
        print(f"blocker_counts:               {dict(blocker_counts)}")
        print(
            f"near_dte_error median/p95:    "
            f"{summary['near_dte_error_median']} / "
            f"{summary['near_dte_error_p95']}"
        )
        print(
            f"far_dte_error median/p95:     "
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
        for warning in warnings:
            print(f"  WARNING: {warning}")
        print(f"blocker_count:                {len(blockers)}")
        for blocker in blockers:
            print(f"  BLOCKER: {blocker}")
        print(f"next_gate:                    {next_gate}")
        print(f"jsonl:                        {jsonl_path}")
        print(f"csv:                          {csv_path}")
        print(f"contract:                     {contract_path}")
        print(f"summary:                      {summary_path}")

    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
