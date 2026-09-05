
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

VERSION = "1.0.211"

INDEX_DIR_REL = Path(
    "artifacts/expectancy_quote_history_index_v1534"
)
INDEX_DB_REL = INDEX_DIR_REL / "signalforge_option_history_index_v1534.sqlite"
INDEX_MANIFEST_REL = INDEX_DIR_REL / "signalforge_option_history_index_v1534_manifest.json"

INVENTORY_DIR_REL = Path(
    "artifacts/option_quote_daily_location_inventory_v142a_20260822T095647Z"
)
INVENTORY_SUMMARY_REL = (
    INVENTORY_DIR_REL / "option_quote_daily_location_inventory_summary.json"
)
INVENTORY_INSPECTED_REL = (
    INVENTORY_DIR_REL / "option_quote_daily_inspected.csv"
)
INVENTORY_ALL_REL = (
    INVENTORY_DIR_REL / "option_quote_daily_all_candidates.csv"
)

WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_located_historical_quote_index_inspector_v1211"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

REFERENCE_DATE_COUNT = 1282
REFERENCE_SYMBOL_COUNT = 176
KNOWN_DATE = "2026-07-10"

DATE_NAME_TOKENS = {
    "date", "day", "quote_date", "as_of", "decision_date",
    "observation_date", "trade_date", "timestamp", "datetime",
}
SYMBOL_NAME_TOKENS = {
    "symbol", "ticker", "underlying", "underlying_symbol",
}

MAX_TABLES_TO_PROFILE = 20
MAX_DATE_COLUMN_CANDIDATES = 30
MAX_SQL_PROGRESS_CALLBACKS = 30000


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


def sqlite_readonly(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def query_bounded(
    conn: sqlite3.Connection,
    sql: str,
    params: tuple[Any, ...] = (),
) -> tuple[list[sqlite3.Row] | None, str | None]:
    callbacks = {"n": 0}

    def progress():
        callbacks["n"] += 1
        if callbacks["n"] > MAX_SQL_PROGRESS_CALLBACKS:
            return 1
        return 0

    conn.set_progress_handler(progress, 10000)
    try:
        rows = conn.execute(sql, params).fetchall()
        return rows, None
    except sqlite3.OperationalError as exc:
        return None, str(exc)
    finally:
        conn.set_progress_handler(None, 0)


def sqlite_schema(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT type, name, tbl_name, sql
        FROM sqlite_master
        WHERE type IN ('table','index','view')
        ORDER BY type, name
        """
    ).fetchall()

    objects = [
        {
            "type": row["type"],
            "name": row["name"],
            "table_name": row["tbl_name"],
            "sql": row["sql"],
        }
        for row in rows
    ]

    tables = []

    for row in objects:
        if row["type"] != "table":
            continue
        name = row["name"]
        if name.startswith("sqlite_"):
            continue

        cols = conn.execute(
            f"PRAGMA table_info({qident(name)})"
        ).fetchall()
        indexes = conn.execute(
            f"PRAGMA index_list({qident(name)})"
        ).fetchall()

        index_details = []
        for idx in indexes:
            idx_name = idx["name"]
            idx_cols = conn.execute(
                f"PRAGMA index_info({qident(idx_name)})"
            ).fetchall()
            index_details.append({
                "name": idx_name,
                "unique": bool(idx["unique"]),
                "origin": idx["origin"],
                "columns": [x["name"] for x in idx_cols],
            })

        tables.append({
            "name": name,
            "columns": [
                {
                    "cid": c["cid"],
                    "name": c["name"],
                    "normalized_name": nk(c["name"]),
                    "type": c["type"],
                    "notnull": bool(c["notnull"]),
                    "pk": bool(c["pk"]),
                }
                for c in cols
            ],
            "indexes": index_details,
        })

    return {
        "objects": objects,
        "tables": tables,
    }


def classify_columns(table: dict[str, Any]) -> dict[str, list[str]]:
    date_cols = []
    symbol_cols = []

    for col in table["columns"]:
        norm = col["normalized_name"]

        if (
            norm in DATE_NAME_TOKENS
            or norm.endswith("_date")
            or norm.startswith("date_")
            or "quote_date" in norm
            or "as_of" in norm
            or "timestamp" in norm
        ):
            # Expiration is not an observation date.
            if "expir" not in norm:
                date_cols.append(col["name"])

        if (
            norm in SYMBOL_NAME_TOKENS
            or norm.endswith("_symbol")
            or norm.startswith("symbol_")
        ):
            dateish = "expir" in norm
            if not dateish:
                symbol_cols.append(col["name"])

    return {
        "date_columns": date_cols,
        "symbol_columns": symbol_cols,
    }


def profile_table(
    conn: sqlite3.Connection,
    table: dict[str, Any],
) -> dict[str, Any]:
    name = table["name"]
    classified = classify_columns(table)

    result = {
        "table": name,
        **classified,
        "profiles": [],
    }

    date_cols = classified["date_columns"][:4]
    symbol_cols = classified["symbol_columns"][:3]

    for date_col in date_cols:
        sql = (
            f"SELECT "
            f"COUNT(DISTINCT {qident(date_col)}) AS distinct_dates, "
            f"MIN({qident(date_col)}) AS min_date, "
            f"MAX({qident(date_col)}) AS max_date "
            f"FROM {qident(name)} "
            f"WHERE {qident(date_col)} IS NOT NULL"
        )
        rows, error = query_bounded(conn, sql)

        rec = {
            "date_column": date_col,
            "date_profile_error": error,
            "distinct_dates": None,
            "min_date": None,
            "max_date": None,
            "symbol_profiles": [],
        }

        if rows:
            row = rows[0]
            rec["distinct_dates"] = row["distinct_dates"]
            rec["min_date"] = row["min_date"]
            rec["max_date"] = row["max_date"]

        for symbol_col in symbol_cols:
            sql = (
                f"SELECT COUNT(DISTINCT {qident(symbol_col)}) AS distinct_symbols "
                f"FROM {qident(name)} "
                f"WHERE {qident(symbol_col)} IS NOT NULL"
            )
            srows, serror = query_bounded(conn, sql)
            distinct_symbols = (
                srows[0]["distinct_symbols"] if srows else None
            )

            known_sql = (
                f"SELECT COUNT(DISTINCT {qident(symbol_col)}) AS symbols_on_date "
                f"FROM {qident(name)} "
                f"WHERE {qident(date_col)} = ?"
            )
            krows, kerror = query_bounded(
                conn,
                known_sql,
                (KNOWN_DATE,),
            )
            symbols_on_known = (
                krows[0]["symbols_on_date"] if krows else None
            )

            rec["symbol_profiles"].append({
                "symbol_column": symbol_col,
                "distinct_symbols": distinct_symbols,
                "profile_error": serror,
                "symbols_on_known_date": symbols_on_known,
                "known_date_error": kerror,
            })

        result["profiles"].append(rec)

    return result


def best_profile(profiles: list[dict[str, Any]]) -> dict[str, Any] | None:
    candidates = []

    for table in profiles:
        for profile in table.get("profiles", []):
            date_count = profile.get("distinct_dates")
            if date_count is None:
                continue

            symbol_profiles = profile.get("symbol_profiles") or []
            if not symbol_profiles:
                candidates.append({
                    "table": table["table"],
                    "date_column": profile["date_column"],
                    "distinct_dates": date_count,
                    "min_date": profile.get("min_date"),
                    "max_date": profile.get("max_date"),
                    "symbol_column": None,
                    "distinct_symbols": None,
                    "symbols_on_known_date": None,
                    "score": -abs(date_count - REFERENCE_DATE_COUNT),
                })
                continue

            for sp in symbol_profiles:
                symbol_count = sp.get("distinct_symbols")
                score = -abs(date_count - REFERENCE_DATE_COUNT)
                if symbol_count is not None:
                    score -= abs(
                        symbol_count - REFERENCE_SYMBOL_COUNT
                    ) * 2

                # Strong boosts for exact historical tuple.
                if date_count == REFERENCE_DATE_COUNT:
                    score += 1000
                if symbol_count == REFERENCE_SYMBOL_COUNT:
                    score += 500
                if sp.get("symbols_on_known_date") == 123:
                    score += 250

                candidates.append({
                    "table": table["table"],
                    "date_column": profile["date_column"],
                    "distinct_dates": date_count,
                    "min_date": profile.get("min_date"),
                    "max_date": profile.get("max_date"),
                    "symbol_column": sp["symbol_column"],
                    "distinct_symbols": symbol_count,
                    "symbols_on_known_date": sp.get(
                        "symbols_on_known_date"
                    ),
                    "score": score,
                })

    if not candidates:
        return None

    candidates.sort(
        key=lambda x: (
            -x["score"],
            abs(
                (x["distinct_dates"] or 0)
                - REFERENCE_DATE_COUNT
            ),
        )
    )
    return candidates[0]


def extract_calendar(
    conn: sqlite3.Connection,
    table: str,
    date_column: str,
) -> tuple[list[str] | None, str | None]:
    sql = (
        f"SELECT DISTINCT {qident(date_column)} AS d "
        f"FROM {qident(table)} "
        f"WHERE {qident(date_column)} IS NOT NULL "
        f"ORDER BY {qident(date_column)}"
    )
    rows, error = query_bounded(conn, sql)
    if rows is None:
        return None, error

    dates = []
    for row in rows:
        value = row["d"]
        if value is None:
            continue
        dates.append(str(value))

    return dates, None


def inspect_csv_header_sample(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {
            "path": str(path),
            "exists": False,
        }

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
        newline="",
    ) as f:
        reader = csv.reader(f)
        header = next(reader, [])
        sample = []
        for _ in range(5):
            try:
                sample.append(next(reader))
            except StopIteration:
                break

    return {
        "path": str(path),
        "exists": True,
        "size_bytes": path.stat().st_size,
        "header": header,
        "normalized_header": [nk(x) for x in header],
        "sample_rows": sample,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "db": repo / INDEX_DB_REL,
        "manifest": repo / INDEX_MANIFEST_REL,
        "inventory_summary": repo / INVENTORY_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing located source {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- located historical quote index inspector v1.0.211 ---")
    print(f"SQLite index:                 {required['db']}")
    print(f"manifest:                     {required['manifest']}")
    print(f"daily-location inventory:     {required['inventory_summary']}")
    print("repository search:            NO")
    print("option-chain materialization: NO")
    print("SQLite mode:                  READ ONLY")
    print()

    manifest = read_json(required["manifest"])
    inventory_summary = read_json(required["inventory_summary"])

    inspected_csv = inspect_csv_header_sample(
        repo / INVENTORY_INSPECTED_REL
    )
    all_csv = inspect_csv_header_sample(
        repo / INVENTORY_ALL_REL
    )

    conn = sqlite_readonly(required["db"])
    try:
        schema = sqlite_schema(conn)

        print("--- SQLite tables ---")
        for table in schema["tables"]:
            classified = classify_columns(table)
            print(
                f"{table['name']}: "
                f"date_cols={classified['date_columns']} "
                f"symbol_cols={classified['symbol_columns']} "
                f"indexes={len(table['indexes'])}"
            )
        print()

        candidate_tables = [
            t for t in schema["tables"]
            if classify_columns(t)["date_columns"]
        ][:MAX_TABLES_TO_PROFILE]

        print("--- bounded table profiles ---")
        profiles = []
        for i, table in enumerate(candidate_tables, 1):
            rec = profile_table(conn, table)
            profiles.append(rec)

            print(
                f"{i}/{len(candidate_tables)} table={table['name']}"
            )
            for p in rec["profiles"]:
                print(
                    f"  date={p['date_column']} "
                    f"distinct_dates={p['distinct_dates']} "
                    f"range={p['min_date']}..{p['max_date']} "
                    f"error={p['date_profile_error']}"
                )
                for sp in p["symbol_profiles"]:
                    print(
                        f"    symbol={sp['symbol_column']} "
                        f"distinct_symbols={sp['distinct_symbols']} "
                        f"2026-07-10={sp['symbols_on_known_date']} "
                        f"error={sp['profile_error'] or sp['known_date_error']}"
                    )
        print()

        best = best_profile(profiles)

        blockers = []
        warnings = []
        calendar_dates = None
        calendar_error = None

        if best is None:
            blockers.append(
                "no_date_bearing_table_profile_recovered_from_located_sqlite"
            )
        else:
            print("--- best historical index profile ---")
            print(json.dumps(best, indent=2, sort_keys=True))
            print()

            # Extract a durable calendar when the profile is plausibly
            # historical. Exact 1282/176 is ideal, but do not require the old
            # counts if the physical index clearly exposes a broad history.
            if (
                best["distinct_dates"] is not None
                and best["distinct_dates"] >= 1000
            ):
                calendar_dates, calendar_error = extract_calendar(
                    conn,
                    best["table"],
                    best["date_column"],
                )

                if calendar_dates is None:
                    blockers.append(
                        "calendar_extraction_from_best_sqlite_profile_failed:"
                        + str(calendar_error)
                    )
            else:
                blockers.append(
                    "best_sqlite_profile_does_not_expose_broad_historical_calendar:"
                    + str(best["distinct_dates"])
                )

        if best is not None:
            if best.get("distinct_dates") != REFERENCE_DATE_COUNT:
                warnings.append(
                    "located_index_distinct_date_count_differs_from_prior_"
                    f"{REFERENCE_DATE_COUNT}:{best.get('distinct_dates')}"
                )

            if (
                best.get("distinct_symbols") is not None
                and best.get("distinct_symbols") != REFERENCE_SYMBOL_COUNT
            ):
                warnings.append(
                    "located_index_distinct_symbol_count_differs_from_prior_"
                    f"{REFERENCE_SYMBOL_COUNT}:{best.get('distinct_symbols')}"
                )

            if (
                best.get("symbols_on_known_date") is not None
                and best.get("symbols_on_known_date") != 123
            ):
                warnings.append(
                    "located_index_2026_07_10_symbol_count_differs_from_"
                    f"prior_123:{best.get('symbols_on_known_date')}"
                )

        if calendar_dates is not None:
            if KNOWN_DATE not in set(calendar_dates):
                blockers.append(
                    "extracted_calendar_missing_known_date_2026_07_10"
                )

            if len(calendar_dates) < 1000:
                blockers.append(
                    f"extracted_calendar_too_short:{len(calendar_dates)}"
                )

        ready = not blockers

        if ready:
            decision = "LOCATED_HISTORICAL_QUOTE_INDEX_CALENDAR_PROVEN"
            next_gate = "BUILD_HISTORICAL_PHYSICAL_SURFACE_PANEL_FROM_INDEX_CALENDAR"
        else:
            decision = "LOCATED_HISTORICAL_QUOTE_INDEX_INSPECTION_BLOCKED"
            next_gate = "INSPECT_ONLY_IDENTIFIED_SQLITE_TABLE_OR_INVENTORY_DATE_FIELD"

        out_dir = repo / OUT_DIR_REL
        out_dir.mkdir(parents=True, exist_ok=True)

        calendar_path = (
            out_dir / "historical_option_observation_calendar_v1211.json"
        )
        if calendar_dates is not None:
            write_json(calendar_path, {
                "runtime_version": VERSION,
                "source_sqlite": str(required["db"]),
                "source_table": best["table"],
                "source_date_column": best["date_column"],
                "source_symbol_column": best.get("symbol_column"),
                "date_count": len(calendar_dates),
                "first_date": calendar_dates[0] if calendar_dates else None,
                "last_date": calendar_dates[-1] if calendar_dates else None,
                "known_date_present": KNOWN_DATE in set(calendar_dates),
                "dates": calendar_dates,
            })

        evidence = {
            "artifact_type": (
                "signalforge_located_historical_quote_index_inspector_evidence"
            ),
            "runtime_version": VERSION,
            "sqlite_path": str(required["db"]),
            "sqlite_size_bytes": required["db"].stat().st_size,
            "manifest_path": str(required["manifest"]),
            "manifest": manifest,
            "inventory_summary_path": str(required["inventory_summary"]),
            "inventory_summary": inventory_summary,
            "inventory_inspected_csv": inspected_csv,
            "inventory_all_candidates_csv": all_csv,
            "sqlite_schema": schema,
            "table_profiles": profiles,
            "best_profile": best,
            "calendar_extract_error": calendar_error,
            "calendar_path": (
                str(calendar_path)
                if calendar_dates is not None
                else None
            ),
            "calendar_date_count": (
                len(calendar_dates)
                if calendar_dates is not None
                else None
            ),
            "repository_search_used": False,
            "sqlite_readonly": True,
        }
        evidence_path = (
            out_dir / "located_historical_quote_index_inspector_evidence_v1211.json"
        )
        write_json(evidence_path, evidence)

        summary = {
            "artifact_type": (
                "signalforge_located_historical_quote_index_inspector_summary"
            ),
            "runtime_version": VERSION,
            "is_ready": ready,
            "decision": decision,
            "sqlite_table_count": len(schema["tables"]),
            "profiled_table_count": len(profiles),
            "best_profile": best,
            "calendar_date_count": (
                len(calendar_dates)
                if calendar_dates is not None
                else None
            ),
            "calendar_first_date": (
                calendar_dates[0]
                if calendar_dates
                else None
            ),
            "calendar_last_date": (
                calendar_dates[-1]
                if calendar_dates
                else None
            ),
            "known_date_present": (
                KNOWN_DATE in set(calendar_dates)
                if calendar_dates is not None
                else False
            ),
            "warning_count": len(warnings),
            "warnings": warnings,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "calendar": (
                str(calendar_path)
                if calendar_dates is not None
                else None
            ),
            "next_gate": next_gate,
            "evidence": str(evidence_path),
        }
        summary_path = (
            out_dir / "located_historical_quote_index_inspector_summary_v1211.json"
        )
        write_json(summary_path, summary)

        print("--- compact result ---")
        print(f"is_ready:                     {ready}")
        print(f"decision:                     {decision}")
        print(f"sqlite_tables:                {len(schema['tables'])}")
        print(f"profiled_tables:              {len(profiles)}")
        print(f"best_profile:                 {best}")
        print(
            f"calendar_date_count:          "
            f"{summary['calendar_date_count']}"
        )
        print(
            f"calendar_first_date:          "
            f"{summary['calendar_first_date']}"
        )
        print(
            f"calendar_last_date:           "
            f"{summary['calendar_last_date']}"
        )
        print(
            f"known_date_2026_07_10:        "
            f"{summary['known_date_present']}"
        )
        print(f"warning_count:                {len(warnings)}")
        for warning in warnings:
            print(f"  WARNING: {warning}")
        print(f"blocker_count:                {len(blockers)}")
        for blocker in blockers:
            print(f"  BLOCKER: {blocker}")
        print(f"next_gate:                    {next_gate}")
        print(f"calendar:                     {summary['calendar']}")
        print(f"evidence:                     {evidence_path}")
        print(f"summary:                      {summary_path}")

    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
