from __future__ import annotations

import csv
import hashlib
import inspect
import json
import os
import re
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from signalforge.backtesting import (
    all_structure_bulk_outcome_parity_preflight as parity,
)
from signalforge.backtesting import (
    multi_expiration_coordinated_close_policy_economic_preflight as preflight,
)

SCHEMA_VERSION = (
    "signalforge_multi_expiration_parity_engine_classification_diagnostic.v1"
)
ARTIFACT_TYPE = (
    "signalforge_multi_expiration_parity_engine_classification_diagnostic"
)

EXPECTED_SELECTED_ROWS = 739_283
EXPECTED_PARITY_SOURCE_SHA256 = (
    "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
)
EXPECTED_PREFLIGHT_SOURCE_SHA256 = (
    "ddce4f89f2a4785d72a183f5f2da779d73afae02dff56693424152450e800e59"
)

CANDIDATE_COLUMN_PATTERN = re.compile(
    r"(expiration|multi|same|geometry|lifecycle|contract|strategy|calendar|diagonal)",
    re.IGNORECASE,
)


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _relation_inventory(connection: Any, prefix: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT table_schema,table_name,table_type
          FROM information_schema.tables
         WHERE table_name LIKE ?
         ORDER BY table_name
        """,
        [f"{prefix}_%"],
    ).fetchall()
    return [
        {
            "table_schema": clean(schema),
            "relation_name": clean(name),
            "relation_type": clean(kind),
        }
        for schema, name, kind in rows
    ]


def _describe_relations(
    connection: Any,
    inventory: Sequence[Mapping[str, Any]],
    pass_name: str,
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for item in inventory:
        relation = clean(item["relation_name"])
        for row in connection.execute(
            f"DESCRIBE {quote_identifier(relation)}"
        ).fetchall():
            output.append(
                {
                    "pass_name": pass_name,
                    "relation_name": relation,
                    "column_name": clean(row[0]),
                    "column_type": clean(row[1]),
                    "null": clean(row[2]),
                    "key": clean(row[3]),
                    "default": clean(row[4]),
                    "extra": clean(row[5]),
                    "classification_candidate":
                        bool(CANDIDATE_COLUMN_PATTERN.search(clean(row[0]))),
                }
            )
    return output


def _candidate_value_counts(
    connection: Any,
    schema_rows: Sequence[Mapping[str, Any]],
    pass_name: str,
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in schema_rows:
        if not bool(row.get("classification_candidate")):
            continue
        relation = clean(row["relation_name"])
        column = clean(row["column_name"])
        key = (relation, column)
        if key in seen:
            continue
        seen.add(key)
        try:
            values = connection.execute(
                f"""
                SELECT CAST({quote_identifier(column)} AS VARCHAR) AS value,
                       COUNT(*)::BIGINT AS row_count
                  FROM {quote_identifier(relation)}
                 GROUP BY 1
                 ORDER BY row_count DESC,value
                 LIMIT 25
                """
            ).fetchall()
        except Exception as error:
            output.append(
                {
                    "pass_name": pass_name,
                    "relation_name": relation,
                    "column_name": column,
                    "value": "",
                    "row_count": "",
                    "query_error": str(error),
                }
            )
            continue
        for value, count in values:
            output.append(
                {
                    "pass_name": pass_name,
                    "relation_name": relation,
                    "column_name": column,
                    "value": clean(value),
                    "row_count": int(count),
                    "query_error": "",
                }
            )
    return output


def _source_geometry(connection: Any) -> dict[str, int]:
    row = connection.execute(
        """
        WITH geometry AS (
            SELECT structure_id,
                   COUNT(DISTINCT CAST(expiration AS DATE))::INTEGER
                       AS distinct_expiration_count
              FROM legs_all
             GROUP BY structure_id
        )
        SELECT COUNT(*)::BIGINT,
               SUM(CASE WHEN distinct_expiration_count=1
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN distinct_expiration_count>1
                        THEN 1 ELSE 0 END)::BIGINT,
               MIN(distinct_expiration_count)::INTEGER,
               MAX(distinct_expiration_count)::INTEGER
          FROM geometry
        """
    ).fetchone()
    return {
        "structure_count": int(row[0] or 0),
        "single_expiration_structure_count": int(row[1] or 0),
        "multi_expiration_structure_count": int(row[2] or 0),
        "minimum_distinct_expiration_count": int(row[3] or 0),
        "maximum_distinct_expiration_count": int(row[4] or 0),
    }


def _state_counts(connection: Any, prefix: str) -> dict[str, int]:
    rows = connection.execute(
        f"""
        SELECT data_state,COUNT(*)::BIGINT
          FROM {quote_identifier(prefix + "_planning_outcomes")}
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    return {clean(state): int(count) for state, count in rows}


def _capture_pass(
    connection: Any,
    *,
    pass_name: str,
    prefix: str,
    force_common_leg_expiration: bool,
) -> dict[str, Any]:
    preflight._replace_source_views(
        connection,
        force_common_leg_expiration=force_common_leg_expiration,
    )
    source_geometry = _source_geometry(connection)

    parity.build_scope_tables(
        connection,
        prefix=prefix,
        structure_filter_sql="TRUE",
    )
    states = _state_counts(connection, prefix)
    inventory = _relation_inventory(connection, prefix)
    schema_rows = _describe_relations(connection, inventory, pass_name)
    value_rows = _candidate_value_counts(
        connection,
        schema_rows,
        pass_name,
    )
    return {
        "pass_name": pass_name,
        "prefix": prefix,
        "force_common_leg_expiration": force_common_leg_expiration,
        "source_geometry": source_geometry,
        "state_counts": states,
        "relation_inventory": inventory,
        "schema_rows": schema_rows,
        "candidate_value_rows": value_rows,
    }


def _source_excerpts(path: Path) -> tuple[list[dict[str, Any]], str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    pattern = re.compile(
        r"(multi_expiration_contract_only|multi.?expiration|"
        r"distinct_expiration|earliest_expiration|latest_expiration|"
        r"calendar_spread|diagonal_spread|data_state)",
        re.IGNORECASE,
    )
    matched_lines = [
        index
        for index, line in enumerate(lines, start=1)
        if pattern.search(line)
    ]
    ranges: list[tuple[int, int]] = []
    for line_number in matched_lines:
        start = max(1, line_number - 5)
        end = min(len(lines), line_number + 8)
        if ranges and start <= ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))

    excerpt_rows: list[dict[str, Any]] = []
    rendered: list[str] = []
    for start, end in ranges:
        rendered.append(f"\n--- lines {start}-{end} ---")
        for line_number in range(start, end + 1):
            line = lines[line_number - 1]
            excerpt_rows.append(
                {
                    "start_line": start,
                    "end_line": end,
                    "line_number": line_number,
                    "source_line": line,
                }
            )
            rendered.append(f"{line_number:05d}: {line}")
    return excerpt_rows, "\n".join(rendered).lstrip() + "\n"


def run_diagnostic(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    parity_path = Path(inspect.getsourcefile(parity) or "")
    preflight_path = Path(inspect.getsourcefile(preflight) or "")
    if not parity_path.is_file():
        raise FileNotFoundError(f"Parity source is unavailable: {parity_path}")
    if not preflight_path.is_file():
        raise FileNotFoundError(
            f"Economic-preflight source is unavailable: {preflight_path}"
        )
    if sha256(parity_path) != EXPECTED_PARITY_SOURCE_SHA256:
        raise ValueError("Installed parity source hash changed.")
    if sha256(preflight_path) != EXPECTED_PREFLIGHT_SOURCE_SHA256:
        raise ValueError("Installed economic-preflight source hash changed.")

    inputs = preflight.discover_inputs(repo_root)
    connection = preflight._open_connection(
        inputs=inputs,
        temp_directory=(
            repo_root
            / "artifacts"
            / "multi_expiration_parity_classification_diagnostic"
            / "duckdb_tmp"
        ),
        threads=threads,
        memory_limit=memory_limit,
    )

    connection.execute(
        "CREATE TEMP TABLE original_structures_all AS "
        "SELECT * FROM structures_all"
    )
    connection.execute(
        "CREATE TEMP TABLE original_legs_all AS "
        "SELECT * FROM legs_all"
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE selected_policy_rows AS
        SELECT *
          FROM reference_selected
         WHERE coordinated_close_policy_id=
               {preflight.sql_literal(preflight.POLICY_ID)}
        """
    )
    selected_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM selected_policy_rows"
        ).fetchone()[0]
    )

    structure_columns = preflight._relation_columns(
        connection,
        "original_structures_all",
    )
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_structures AS "
        + preflight.policy_structure_projection_sql(structure_columns)
    )
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_legs_actual AS "
        + preflight.policy_leg_projection_sql(
            force_common_expiration=False
        )
    )
    connection.execute(
        "CREATE TEMP TABLE coordinated_source_legs_forced AS "
        + preflight.policy_leg_projection_sql(
            force_common_expiration=True
        )
    )

    print("[diagnostic] actual multi-expiration source pass", flush=True)
    actual = _capture_pass(
        connection,
        pass_name="actual_leg_expirations",
        prefix="diag_actual",
        force_common_leg_expiration=False,
    )
    connection.execute("DROP VIEW IF EXISTS structures_all")
    connection.execute("DROP VIEW IF EXISTS legs_all")
    preflight._drop_scope(connection, "diag_actual")

    print("[diagnostic] forced common-expiration source pass", flush=True)
    forced = _capture_pass(
        connection,
        pass_name="forced_common_leg_expiration",
        prefix="diag_forced",
        force_common_leg_expiration=True,
    )

    excerpt_rows, excerpt_text = _source_excerpts(parity_path)
    excerpt_csv = output_dir / (
        "signalforge_multi_expiration_parity_classification_source_excerpts.csv"
    )
    excerpt_txt = output_dir / (
        "signalforge_multi_expiration_parity_classification_source_excerpts.txt"
    )
    schema_csv = output_dir / (
        "signalforge_multi_expiration_parity_classification_relation_schema.csv"
    )
    values_csv = output_dir / (
        "signalforge_multi_expiration_parity_classification_candidate_values.csv"
    )
    inventory_csv = output_dir / (
        "signalforge_multi_expiration_parity_classification_relation_inventory.csv"
    )

    write_csv(excerpt_csv, excerpt_rows)
    excerpt_txt.write_text(excerpt_text, encoding="utf-8")
    write_csv(schema_csv, actual["schema_rows"] + forced["schema_rows"])
    write_csv(
        values_csv,
        actual["candidate_value_rows"] + forced["candidate_value_rows"],
    )
    inventory_rows = []
    for result in (actual, forced):
        for row in result["relation_inventory"]:
            inventory_rows.append(
                {"pass_name": result["pass_name"], **dict(row)}
            )
    write_csv(inventory_csv, inventory_rows)

    actual_contract_only = int(
        actual["state_counts"].get(
            "multi_expiration_contract_only",
            0,
        )
    )
    forced_contract_only = int(
        forced["state_counts"].get(
            "multi_expiration_contract_only",
            0,
        )
    )
    forced_source_multi = int(
        forced["source_geometry"][
            "multi_expiration_structure_count"
        ]
    )

    checks = {
        "selected_rows_exact":
            selected_count == EXPECTED_SELECTED_ROWS,
        "actual_source_multi_expiration_exact":
            int(
                actual["source_geometry"][
                    "multi_expiration_structure_count"
                ]
            )
            == EXPECTED_SELECTED_ROWS,
        "actual_contract_only_exact":
            actual_contract_only == EXPECTED_SELECTED_ROWS,
        "forced_source_single_expiration_exact":
            int(
                forced["source_geometry"][
                    "single_expiration_structure_count"
                ]
            )
            == EXPECTED_SELECTED_ROWS,
        "forced_source_multi_expiration_zero":
            forced_source_multi == 0,
        "forced_contract_only_observed":
            forced_contract_only == EXPECTED_SELECTED_ROWS,
        "parity_source_excerpts_created":
            bool(excerpt_rows),
        "relation_schema_created":
            bool(actual["schema_rows"]) and bool(forced["schema_rows"]),
        "candidate_value_diagnostics_created":
            bool(actual["candidate_value_rows"])
            and bool(forced["candidate_value_rows"]),
        "canonical_mutation_not_performed": True,
        "outcome_merge_not_performed": True,
        "expectancy_not_rebuilt": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    summary_path = output_dir / (
        "signalforge_multi_expiration_parity_engine_"
        "classification_diagnostic_summary.json"
    )
    summary = {
        "adapter_type":
            "multi_expiration_parity_engine_classification_diagnostic_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "parity_source_path": str(parity_path),
            "parity_source_sha256": sha256(parity_path),
            "economic_preflight_source_path": str(preflight_path),
            "economic_preflight_source_sha256": sha256(preflight_path),
            "grid_summary_path": str(inputs["grid_summary_path"]),
            "grid_summary_sha256": sha256(inputs["grid_summary_path"]),
            "reference_selected_parquet_glob": inputs["selected_glob"],
        },
        "metrics": {
            "selected_structure_count": selected_count,
            "actual_source_geometry": actual["source_geometry"],
            "actual_state_counts": actual["state_counts"],
            "forced_source_geometry": forced["source_geometry"],
            "forced_state_counts": forced["state_counts"],
            "forced_geometry_still_contract_only":
                forced_source_multi == 0
                and forced_contract_only == EXPECTED_SELECTED_ROWS,
            "source_excerpt_line_count": len(excerpt_rows),
            "relation_schema_row_count":
                len(actual["schema_rows"]) + len(forced["schema_rows"]),
            "candidate_value_row_count":
                len(actual["candidate_value_rows"])
                + len(forced["candidate_value_rows"]),
        },
        "assessment": {
            "diagnostic_complete": not blockers,
            "economic_preflight_ready": False,
            "native_engine_change_authorized": False,
            "interpretation": (
                "The diagnostic proves whether the parity engine's blanket "
                "multi-expiration classification persists after the source leg "
                "geometry is reduced to one expiration. Installed source excerpts "
                "and intermediate relation values identify the exact independent "
                "classification condition before any native-engine change."
            ),
        },
        "paths": {
            "source_excerpts_csv": str(excerpt_csv),
            "source_excerpts_text": str(excerpt_txt),
            "relation_schema": str(schema_csv),
            "candidate_values": str(values_csv),
            "relation_inventory": str(inventory_csv),
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "use the captured parity-source condition and intermediate relation "
            "values to implement one narrow native coordinated-close override, "
            "then rerun economic parity. Do not merge outcomes or rebuild "
            "expectancy yet."
            if not blockers
            else "resolve diagnostic blockers before changing the parity engine."
        ),
        "canonical_mutation_policy": "none",
        "outcome_merge_performed": False,
        "expectancy_rebuilt": False,
        "training_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    connection.execute("DROP VIEW IF EXISTS structures_all")
    connection.execute("DROP VIEW IF EXISTS legs_all")
    preflight._drop_scope(connection, "diag_forced")
    connection.close()

    print("", flush=True)
    print(
        "--- multi-expiration parity classification diagnostic compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"selected_structure_count: {selected_count:,}", flush=True)
    print(
        "actual_source_multi_expiration_count: "
        f"{actual['source_geometry']['multi_expiration_structure_count']:,}",
        flush=True,
    )
    print(
        "forced_source_multi_expiration_count: "
        f"{forced_source_multi:,}",
        flush=True,
    )
    print(
        "forced_contract_only_count: "
        f"{forced_contract_only:,}",
        flush=True,
    )
    print("economic_preflight_ready: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
