from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


SCHEMA_VERSION = (
    "signalforge_grouped_selected_held_contract_backfill_"
    "shadow_merge.v1_0_0"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_held_contract_backfill_"
    "shadow_merge"
)
MERGE_POLICY_ID = (
    "selected_winner_held_contract_backfill_complete_only.v1"
)
NEW_OUTCOME_SOURCE = "held_contract_backfill_complete"

EXPECTED_BASE_SUMMARY_SHA256 = (
    "79971da01be437710011eb692bbbda6f831b98345b98f9d20cbb3efe99c3dfae"
)
EXPECTED_BASE_STREAM_SHA256 = (
    "1f83d1d57e952b4c97af8128a507e536a7a5643e1b089120bdcf250093d387f0"
)
EXPECTED_RECOMPUTE_SUMMARY_SHA256 = (
    "bf3f3d31afca39d8ac5c02f1acb4a4b0767decddb84f9cd89f4d68a879e5ff55"
)
EXPECTED_RECOMPUTED_OUTCOMES_SHA256 = (
    "27e2f33c0239f056a4d35a706cf7037237f0a28f482b0d92c2b4e3ff0876ca47"
)
EXPECTED_RECOMPUTED_LINEAGE_SHA256 = (
    "61ca67b6b2b6b19a205b04ae960fd9a3d4ffbfc480c39577b7d7e5987b1c7692"
)

EXPECTED_SELECTED_WINNERS = 7_150
EXPECTED_BASE_COMPLETE = 5_146
EXPECTED_BASE_NONCOMPLETE = 2_004
EXPECTED_ORIGINAL_COMPLETE = 4_952
EXPECTED_LOCKED_RECOVERY_COMPLETE = 194
EXPECTED_HELD_BACKFILL_COMPLETE = 1_279
EXPECTED_FINAL_COMPLETE = 6_425
EXPECTED_FINAL_NONCOMPLETE = 725
EXPECTED_FINAL_COMPLETE_FRACTION = (
    EXPECTED_FINAL_COMPLETE / EXPECTED_SELECTED_WINNERS
)
EXPECTED_BASE_SAME_COMPLETE = 4_127
EXPECTED_BASE_MULTI_COMPLETE = 1_019
EXPECTED_FINAL_SAME_COMPLETE = 5_406
EXPECTED_FINAL_MULTI_COMPLETE = 1_019
EXPECTED_LINEAGE_ROWS = 2_915

SELECTION_PRESERVE_COLUMNS = {
    "structure_id",
    "source_strategy_candidate_id",
    "symbol",
    "decision_date",
    "decision_year",
    "strategy",
    "is_current_control",
}

REQUIRED_ECONOMIC_COLUMNS = {
    "data_state",
    "selected_exit_date",
    "entry_net_executable_debit",
    "exit_strategy_executable_value",
    "round_trip_fees_per_contract_dollars",
    "net_pnl_per_contract_dollars",
    "executable_risk_capital_per_contract_dollars",
    "net_executable_adjusted_return",
}


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(
            dict(value),
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                fields.append(key)
    with path.open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as handle:
        if not fields:
            handle.write("")
            return
        writer = csv.DictWriter(
            handle,
            fieldnames=fields,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def relation_columns(
    connection: Any,
    relation_name: str,
) -> list[str]:
    return [
        clean(row[0])
        for row in connection.execute(
            f"DESCRIBE SELECT * FROM {relation_name}"
        ).fetchall()
    ]


def query_dicts(
    connection: Any,
    sql: str,
) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [
        description[0]
        for description in cursor.description
    ]
    return [
        dict(zip(columns, row))
        for row in cursor.fetchall()
    ]


def latest_pinned_summary(
    *,
    repo_root: Path,
    filename: str,
    expected_sha256: str,
    validator: Any,
) -> tuple[Path, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob(filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            value = read_json(path)
        except Exception:
            continue
        if sha256(path) != expected_sha256:
            continue
        if validator(value):
            return path, value
    raise FileNotFoundError(
        f"No ready pinned summary found: {filename}"
    )


def verify_file(
    path: Path,
    expected_sha256: str,
    label: str,
) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {label}: {path}")
    actual = sha256(path)
    if actual != expected_sha256:
        raise ValueError(
            f"{label} changed.\n"
            f"Expected: {expected_sha256}\n"
            f"Actual:   {actual}"
        )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    base_summary_path, base_summary = latest_pinned_summary(
        repo_root=repo_root,
        filename=(
            "signalforge_grouped_selected_winner_locked_"
            "recovery_shadow_merge_summary.json"
        ),
        expected_sha256=EXPECTED_BASE_SUMMARY_SHA256,
        validator=lambda value: (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and int(
                (value.get("metrics") or {}).get(
                    "selected_winner_count"
                )
                or 0
            )
            == EXPECTED_SELECTED_WINNERS
            and int(
                (value.get("metrics") or {}).get(
                    "complete_selected_winner_count"
                )
                or 0
            )
            == EXPECTED_BASE_COMPLETE
            and int(
                (value.get("metrics") or {}).get(
                    "remaining_noncomplete_count"
                )
                or 0
            )
            == EXPECTED_BASE_NONCOMPLETE
        ),
    )
    recompute_summary_path, recompute_summary = (
        latest_pinned_summary(
            repo_root=repo_root,
            filename=(
                "signalforge_grouped_selected_held_contract_"
                "backfill_shadow_outcome_recompute_summary.json"
            ),
            expected_sha256=EXPECTED_RECOMPUTE_SUMMARY_SHA256,
            validator=lambda value: (
                bool(value.get("is_ready"))
                and int(value.get("blocker_count") or 0) == 0
                and int(
                    (value.get("metrics") or {}).get(
                        "complete_outcome_count"
                    )
                    or 0
                )
                == EXPECTED_HELD_BACKFILL_COMPLETE
                and bool(
                    (value.get("assessment") or {}).get(
                        "shadow_outcome_merge_authorized"
                    )
                )
            ),
        )
    )

    base_stream_path = Path(
        clean(
            (base_summary.get("cache") or {}).get(
                "shadow_stream_path"
            )
        )
    )
    recomputed_outcomes_path = Path(
        clean(
            (recompute_summary.get("cache") or {}).get(
                "shadow_outcome_parquet"
            )
        )
    )
    recomputed_lineage_path = Path(
        clean(
            (recompute_summary.get("cache") or {}).get(
                "shadow_quote_lineage_parquet"
            )
        )
    )

    verify_file(
        base_stream_path,
        EXPECTED_BASE_STREAM_SHA256,
        "base shadow selected-winner stream",
    )
    verify_file(
        recomputed_outcomes_path,
        EXPECTED_RECOMPUTED_OUTCOMES_SHA256,
        "held-contract recomputed outcomes",
    )
    verify_file(
        recomputed_lineage_path,
        EXPECTED_RECOMPUTED_LINEAGE_SHA256,
        "held-contract quote lineage",
    )

    return {
        "base_summary_path": base_summary_path,
        "base_summary": base_summary,
        "base_stream_path": base_stream_path,
        "recompute_summary_path": recompute_summary_path,
        "recompute_summary": recompute_summary,
        "recomputed_outcomes_path":
            recomputed_outcomes_path,
        "recomputed_lineage_path":
            recomputed_lineage_path,
    }


def open_connection(
    *,
    inputs: Mapping[str, Any],
    temp_directory: Path,
    threads: int,
    memory_limit: str,
) -> Any:
    import duckdb

    temp_directory.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect()
    connection.execute(
        f"PRAGMA threads={max(1, int(threads))}"
    )
    connection.execute(
        "PRAGMA preserve_insertion_order=false"
    )
    connection.execute(
        f"PRAGMA memory_limit={sql_literal(memory_limit)}"
    )
    connection.execute(
        f"PRAGMA temp_directory="
        f"{sql_literal(temp_directory.as_posix())}"
    )
    connection.execute(
        f"""
        CREATE VIEW base_shadow_stream AS
        SELECT *
          FROM read_parquet(
               {sql_literal(
                   Path(inputs["base_stream_path"]).as_posix()
               )}
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW held_backfill_outcomes AS
        SELECT *
          FROM read_parquet(
               {sql_literal(
                   Path(
                       inputs["recomputed_outcomes_path"]
                   ).as_posix()
               )}
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW held_backfill_lineage AS
        SELECT *
          FROM read_parquet(
               {sql_literal(
                   Path(
                       inputs["recomputed_lineage_path"]
                   ).as_posix()
               )}
          )
        """
    )
    return connection


def validate_sources(connection: Any) -> dict[str, Any]:
    base_columns = relation_columns(
        connection,
        "base_shadow_stream",
    )
    outcome_columns = relation_columns(
        connection,
        "held_backfill_outcomes",
    )
    lineage_columns = relation_columns(
        connection,
        "held_backfill_lineage",
    )

    missing_base = sorted(
        {
            "structure_id",
            "decision_date",
            "symbol",
            "data_state",
            "shadow_outcome_source",
            "shadow_merge_policy_id",
            "outcome_geometry_class",
            *REQUIRED_ECONOMIC_COLUMNS,
        }
        - set(base_columns)
    )
    missing_outcomes = sorted(
        {
            "structure_id",
            "data_state",
            "expiration_count",
            *REQUIRED_ECONOMIC_COLUMNS,
        }
        - set(outcome_columns)
    )
    missing_lineage = sorted(
        {
            "structure_id",
            "leg_index",
            "source_kind",
            "selected_close_date",
        }
        - set(lineage_columns)
    )
    if missing_base or missing_outcomes or missing_lineage:
        raise ValueError(
            "Source schema is incomplete: "
            + json.dumps(
                {
                    "base": missing_base,
                    "outcomes": missing_outcomes,
                    "lineage": missing_lineage,
                },
                sort_keys=True,
            )
        )

    base = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT (decision_date,symbol))::BIGINT,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state<>'complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND shadow_outcome_source=
                          'original_selected_outcome'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND shadow_outcome_source=
                          'locked_recovery_complete'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND outcome_geometry_class='same_expiration'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND outcome_geometry_class='multi_expiration'
                     THEN 1 ELSE 0
                   END
               )::BIGINT
          FROM base_shadow_stream
        """
    ).fetchone()

    outcomes = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state<>'complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expiration_count=1
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN expiration_count<>1
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(
                   CASE
                     WHEN selected_exit_date IS NULL
                       OR entry_net_executable_debit IS NULL
                       OR exit_strategy_executable_value IS NULL
                       OR round_trip_fees_per_contract_dollars IS NULL
                       OR net_pnl_per_contract_dollars IS NULL
                       OR executable_risk_capital_per_contract_dollars
                          IS NULL
                       OR executable_risk_capital_per_contract_dollars<=0
                       OR net_executable_adjusted_return IS NULL
                       OR NOT isfinite(
                           net_pnl_per_contract_dollars
                       )
                       OR NOT isfinite(
                           executable_risk_capital_per_contract_dollars
                       )
                       OR NOT isfinite(
                           net_executable_adjusted_return
                       )
                     THEN 1 ELSE 0
                   END
               )::BIGINT
          FROM held_backfill_outcomes
        """
    ).fetchone()

    overlap = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               SUM(
                   CASE WHEN b.data_state='complete'
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN b.data_state<>'complete'
                        THEN 1 ELSE 0 END
               )::BIGINT,
               (
                 SELECT COUNT(*)
                   FROM held_backfill_outcomes n
                   LEFT JOIN base_shadow_stream b USING (structure_id)
                  WHERE b.structure_id IS NULL
               )::BIGINT
          FROM held_backfill_outcomes n
          JOIN base_shadow_stream b USING (structure_id)
        """
    ).fetchone()

    lineage = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT (
                   structure_id,
                   leg_index
               ))::BIGINT,
               COUNT(*)-COUNT(DISTINCT (
                   structure_id,
                   leg_index
               ))::BIGINT
          FROM held_backfill_lineage
        """
    ).fetchone()

    metrics = {
        "base_row_count": int(base[0] or 0),
        "base_structure_count": int(base[1] or 0),
        "base_symbol_date_count": int(base[2] or 0),
        "base_complete_count": int(base[3] or 0),
        "base_noncomplete_count": int(base[4] or 0),
        "base_original_complete_count": int(base[5] or 0),
        "base_locked_recovery_count": int(base[6] or 0),
        "base_same_complete_count": int(base[7] or 0),
        "base_multi_complete_count": int(base[8] or 0),
        "new_outcome_row_count": int(outcomes[0] or 0),
        "new_outcome_structure_count": int(outcomes[1] or 0),
        "new_complete_count": int(outcomes[2] or 0),
        "new_noncomplete_count": int(outcomes[3] or 0),
        "new_same_expiration_count": int(outcomes[4] or 0),
        "new_multi_expiration_count": int(outcomes[5] or 0),
        "new_invalid_economics_count": int(outcomes[6] or 0),
        "base_overlap_count": int(overlap[0] or 0),
        "overlap_previously_complete_count":
            int(overlap[1] or 0),
        "overlap_previously_noncomplete_count":
            int(overlap[2] or 0),
        "new_id_missing_from_base_count":
            int(overlap[3] or 0),
        "lineage_row_count": int(lineage[0] or 0),
        "lineage_structure_count": int(lineage[1] or 0),
        "lineage_structure_leg_count": int(lineage[2] or 0),
        "lineage_duplicate_structure_leg_count":
            int(lineage[3] or 0),
        "base_columns": base_columns,
        "outcome_columns": outcome_columns,
        "lineage_columns": lineage_columns,
    }

    expected = {
        "base_row_count": EXPECTED_SELECTED_WINNERS,
        "base_structure_count": EXPECTED_SELECTED_WINNERS,
        "base_symbol_date_count": EXPECTED_SELECTED_WINNERS,
        "base_complete_count": EXPECTED_BASE_COMPLETE,
        "base_noncomplete_count": EXPECTED_BASE_NONCOMPLETE,
        "base_original_complete_count": EXPECTED_ORIGINAL_COMPLETE,
        "base_locked_recovery_count":
            EXPECTED_LOCKED_RECOVERY_COMPLETE,
        "base_same_complete_count": EXPECTED_BASE_SAME_COMPLETE,
        "base_multi_complete_count": EXPECTED_BASE_MULTI_COMPLETE,
        "new_outcome_row_count": EXPECTED_HELD_BACKFILL_COMPLETE,
        "new_outcome_structure_count":
            EXPECTED_HELD_BACKFILL_COMPLETE,
        "new_complete_count": EXPECTED_HELD_BACKFILL_COMPLETE,
        "new_noncomplete_count": 0,
        "new_same_expiration_count":
            EXPECTED_HELD_BACKFILL_COMPLETE,
        "new_multi_expiration_count": 0,
        "new_invalid_economics_count": 0,
        "base_overlap_count": EXPECTED_HELD_BACKFILL_COMPLETE,
        "overlap_previously_complete_count": 0,
        "overlap_previously_noncomplete_count":
            EXPECTED_HELD_BACKFILL_COMPLETE,
        "new_id_missing_from_base_count": 0,
        "lineage_row_count": EXPECTED_LINEAGE_ROWS,
        "lineage_structure_count":
            EXPECTED_HELD_BACKFILL_COMPLETE,
        "lineage_structure_leg_count": EXPECTED_LINEAGE_ROWS,
        "lineage_duplicate_structure_leg_count": 0,
    }
    for key, expected_value in expected.items():
        if metrics[key] != expected_value:
            raise ValueError(
                f"Source contract changed for {key}: "
                f"{metrics[key]} != {expected_value}"
            )

    return metrics


def build_merge_projection(
    *,
    base_columns: Sequence[str],
    outcome_columns: Sequence[str],
) -> tuple[str, list[str], list[str]]:
    base_set = set(base_columns)
    outcome_set = set(outcome_columns)
    replaceable = [
        column
        for column in base_columns
        if (
            column in outcome_set
            and column not in SELECTION_PRESERVE_COLUMNS
            and column
            not in {
                "shadow_outcome_source",
                "shadow_merge_policy_id",
                "realized_positive_outcome",
                "observed_replay_state",
            }
        )
    ]
    new_columns = [
        column
        for column in outcome_columns
        if column not in base_set
    ]

    projections: list[str] = []
    for column in base_columns:
        quoted = quote_identifier(column)
        if column == "shadow_outcome_source":
            projections.append(
                "CASE WHEN n.structure_id IS NOT NULL "
                f"THEN {sql_literal(NEW_OUTCOME_SOURCE)} "
                f"ELSE b.{quoted} END AS {quoted}"
            )
        elif column == "realized_positive_outcome":
            projections.append(
                "CASE WHEN n.structure_id IS NOT NULL "
                "THEN CASE WHEN n.net_pnl_per_contract_dollars>0 "
                "THEN 1 ELSE 0 END::INTEGER "
                f"ELSE b.{quoted} END AS {quoted}"
            )
        elif column == "observed_replay_state":
            projections.append(
                "CASE WHEN n.structure_id IS NOT NULL "
                "THEN 'replay_usable_complete_outcome' "
                f"ELSE b.{quoted} END AS {quoted}"
            )
        elif column in replaceable:
            projections.append(
                "CASE WHEN n.structure_id IS NOT NULL "
                f"THEN n.{quoted} ELSE b.{quoted} "
                f"END AS {quoted}"
            )
        else:
            projections.append(f"b.{quoted} AS {quoted}")

    for column in new_columns:
        quoted = quote_identifier(column)
        projections.append(f"n.{quoted} AS {quoted}")

    projections.extend(
        [
            (
                "CASE WHEN n.structure_id IS NOT NULL "
                f"THEN {sql_literal(MERGE_POLICY_ID)} "
                "ELSE NULL END "
                "AS held_contract_backfill_merge_policy_id"
            ),
            (
                "CASE WHEN n.structure_id IS NOT NULL "
                "THEN TRUE ELSE FALSE END "
                "AS held_contract_backfill_merge_applied"
            ),
        ]
    )
    return ",\n               ".join(projections), replaceable, new_columns


def difference_count(
    connection: Any,
    *,
    left_sql: str,
    right_sql: str,
) -> int:
    return int(
        connection.execute(
            f"""
            SELECT COUNT(*)
              FROM (
                    ({left_sql})
                    EXCEPT ALL
                    ({right_sql})
                   )
            """
        ).fetchone()[0]
    )


def run_shadow_merge(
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

    inputs = discover_inputs(repo_root)
    cache_key = hashlib.sha256(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "merge_policy_id": MERGE_POLICY_ID,
                "base_summary_sha256":
                    sha256(inputs["base_summary_path"]),
                "base_stream_sha256":
                    sha256(inputs["base_stream_path"]),
                "recompute_summary_sha256":
                    sha256(inputs["recompute_summary_path"]),
                "recomputed_outcomes_sha256":
                    sha256(
                        inputs["recomputed_outcomes_path"]
                    ),
                "recomputed_lineage_sha256":
                    sha256(
                        inputs["recomputed_lineage_path"]
                    ),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    cache_root = (
        repo_root
        / "artifacts/"
          "grouped_selected_held_contract_backfill_"
          "shadow_merge_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)
    stream_path = (
        cache_root
        / "signalforge_grouped_selected_held_contract_"
          "backfill_shadow_merged_selected_winner_stream.parquet"
    )

    connection = open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )
    source_metrics = validate_sources(connection)

    projection, replaceable_columns, new_columns = (
        build_merge_projection(
            base_columns=source_metrics["base_columns"],
            outcome_columns=source_metrics["outcome_columns"],
        )
    )

    connection.execute(
        f"""
        CREATE TEMP VIEW merged_selected_winner_stream AS
        SELECT {projection}
          FROM base_shadow_stream b
          LEFT JOIN held_backfill_outcomes n USING (structure_id)
        """
    )

    temporary = stream_path.with_name(
        stream_path.name + ".tmp"
    )
    if temporary.exists():
        temporary.unlink()
    connection.execute(
        f"""
        COPY (
          SELECT *
            FROM merged_selected_winner_stream
           ORDER BY decision_date,symbol,structure_id
        ) TO {sql_literal(temporary.as_posix())}
        (
          FORMAT PARQUET,
          COMPRESSION ZSTD,
          ROW_GROUP_SIZE 100000
        )
        """
    )
    os.replace(temporary, stream_path)
    connection.execute(
        f"""
        CREATE VIEW materialized_merged_stream AS
        SELECT *
          FROM read_parquet(
               {sql_literal(stream_path.as_posix())}
          )
        """
    )

    final = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT (decision_date,symbol))::BIGINT,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state<>'complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND shadow_outcome_source=
                          'original_selected_outcome'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND shadow_outcome_source=
                          'locked_recovery_complete'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND shadow_outcome_source=
                          {sql_literal(NEW_OUTCOME_SOURCE)}
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN held_contract_backfill_merge_applied
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND outcome_geometry_class='same_expiration'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND outcome_geometry_class='multi_expiration'
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state='complete'
                      AND (
                        selected_exit_date IS NULL
                        OR net_pnl_per_contract_dollars IS NULL
                        OR executable_risk_capital_per_contract_dollars
                           IS NULL
                        OR executable_risk_capital_per_contract_dollars<=0
                        OR net_executable_adjusted_return IS NULL
                        OR NOT isfinite(
                            net_pnl_per_contract_dollars
                        )
                        OR NOT isfinite(
                            executable_risk_capital_per_contract_dollars
                        )
                        OR NOT isfinite(
                            net_executable_adjusted_return
                        )
                      )
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN data_state<>'complete'
                      AND (
                        net_pnl_per_contract_dollars=0
                        OR net_executable_adjusted_return=0
                      )
                     THEN 1 ELSE 0
                   END
               )::BIGINT
          FROM materialized_merged_stream
        """
    ).fetchone()

    final_metrics = {
        "selected_winner_count": int(final[0] or 0),
        "structure_id_count": int(final[1] or 0),
        "symbol_date_count": int(final[2] or 0),
        "complete_count": int(final[3] or 0),
        "noncomplete_count": int(final[4] or 0),
        "original_complete_source_count": int(final[5] or 0),
        "locked_recovery_source_count": int(final[6] or 0),
        "held_backfill_source_count": int(final[7] or 0),
        "held_backfill_merge_applied_count": int(final[8] or 0),
        "same_expiration_complete_count": int(final[9] or 0),
        "multi_expiration_complete_count": int(final[10] or 0),
        "invalid_complete_economics_count": int(final[11] or 0),
        "noncomplete_zero_pnl_count": int(final[12] or 0),
        "complete_fraction":
            int(final[3] or 0) / EXPECTED_SELECTED_WINNERS,
    }

    base_projection = ", ".join(
        f"b.{quote_identifier(column)}"
        for column in source_metrics["base_columns"]
    )
    merged_base_projection = ", ".join(
        f"m.{quote_identifier(column)}"
        for column in source_metrics["base_columns"]
    )
    unaffected_source_to_merged = difference_count(
        connection,
        left_sql=(
            f"SELECT {base_projection} "
            "FROM base_shadow_stream b "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM held_backfill_outcomes n "
            "WHERE n.structure_id=b.structure_id)"
        ),
        right_sql=(
            f"SELECT {merged_base_projection} "
            "FROM materialized_merged_stream m "
            "WHERE NOT m.held_contract_backfill_merge_applied"
        ),
    )
    unaffected_merged_to_source = difference_count(
        connection,
        left_sql=(
            f"SELECT {merged_base_projection} "
            "FROM materialized_merged_stream m "
            "WHERE NOT m.held_contract_backfill_merge_applied"
        ),
        right_sql=(
            f"SELECT {base_projection} "
            "FROM base_shadow_stream b "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM held_backfill_outcomes n "
            "WHERE n.structure_id=b.structure_id)"
        ),
    )

    payload_columns = [
        column
        for column in source_metrics["outcome_columns"]
        if column not in SELECTION_PRESERVE_COLUMNS
    ]
    payload_source = ", ".join(
        f"n.{quote_identifier(column)}"
        for column in payload_columns
    )
    payload_merged = ", ".join(
        f"m.{quote_identifier(column)}"
        for column in payload_columns
    )
    payload_source_to_merged = difference_count(
        connection,
        left_sql=(
            f"SELECT {payload_source} "
            "FROM held_backfill_outcomes n"
        ),
        right_sql=(
            f"SELECT {payload_merged} "
            "FROM materialized_merged_stream m "
            "WHERE m.held_contract_backfill_merge_applied"
        ),
    )
    payload_merged_to_source = difference_count(
        connection,
        left_sql=(
            f"SELECT {payload_merged} "
            "FROM materialized_merged_stream m "
            "WHERE m.held_contract_backfill_merge_applied"
        ),
        right_sql=(
            f"SELECT {payload_source} "
            "FROM held_backfill_outcomes n"
        ),
    )

    preserve_columns = [
        column
        for column in source_metrics["base_columns"]
        if column in SELECTION_PRESERVE_COLUMNS
    ]
    preserve_source = ", ".join(
        f"b.{quote_identifier(column)}"
        for column in preserve_columns
    )
    preserve_merged = ", ".join(
        f"m.{quote_identifier(column)}"
        for column in preserve_columns
    )
    preserve_source_to_merged = difference_count(
        connection,
        left_sql=(
            f"SELECT {preserve_source} "
            "FROM base_shadow_stream b "
            "JOIN held_backfill_outcomes n USING (structure_id)"
        ),
        right_sql=(
            f"SELECT {preserve_merged} "
            "FROM materialized_merged_stream m "
            "WHERE m.held_contract_backfill_merge_applied"
        ),
    )
    preserve_merged_to_source = difference_count(
        connection,
        left_sql=(
            f"SELECT {preserve_merged} "
            "FROM materialized_merged_stream m "
            "WHERE m.held_contract_backfill_merge_applied"
        ),
        right_sql=(
            f"SELECT {preserve_source} "
            "FROM base_shadow_stream b "
            "JOIN held_backfill_outcomes n USING (structure_id)"
        ),
    )

    state_rows = query_dicts(
        connection,
        """
        SELECT shadow_outcome_source,
               data_state,
               COUNT(*)::BIGINT AS structure_count
          FROM materialized_merged_stream
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )
    by_year_rows = query_dicts(
        connection,
        """
        SELECT decision_year,
               COUNT(*)::BIGINT AS selected_winner_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_count,
               SUM(CASE WHEN data_state<>'complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS noncomplete_count,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return
                        ELSE NULL END
               ) AS observed_average_adjusted_return,
               AVG(
                   CASE WHEN data_state='complete'
                         AND net_pnl_per_contract_dollars>0
                        THEN 1.0
                        WHEN data_state='complete'
                        THEN 0.0
                        ELSE NULL END
               ) AS observed_positive_outcome_fraction
          FROM materialized_merged_stream
         GROUP BY 1
         ORDER BY 1
        """,
    )
    cohort_rows = query_dicts(
        connection,
        """
        SELECT shadow_outcome_source,
               COUNT(*)::BIGINT AS structure_count,
               AVG(net_pnl_per_contract_dollars)
                   AS average_net_pnl_per_contract_dollars,
               MEDIAN(net_pnl_per_contract_dollars)
                   AS median_net_pnl_per_contract_dollars,
               AVG(net_executable_adjusted_return)
                   AS average_net_executable_adjusted_return,
               MEDIAN(net_executable_adjusted_return)
                   AS median_net_executable_adjusted_return,
               AVG(
                   CASE WHEN net_pnl_per_contract_dollars>0
                        THEN 1.0 ELSE 0.0 END
               ) AS positive_outcome_fraction
          FROM materialized_merged_stream
         WHERE data_state='complete'
         GROUP BY 1
         ORDER BY 1
        """,
    )

    checks = {
        "base_summary_exact": True,
        "base_stream_exact": True,
        "recompute_summary_exact": True,
        "recomputed_outcomes_exact": True,
        "recomputed_lineage_exact": True,
        "source_scope_exact": True,
        "new_outcomes_replace_only_noncomplete":
            source_metrics[
                "overlap_previously_complete_count"
            ]
            == 0,
        "new_ids_all_exist_in_base":
            source_metrics[
                "new_id_missing_from_base_count"
            ]
            == 0,
        "selected_winner_rows_exact":
            final_metrics["selected_winner_count"]
            == EXPECTED_SELECTED_WINNERS,
        "structure_ids_unique":
            final_metrics["structure_id_count"]
            == EXPECTED_SELECTED_WINNERS,
        "symbol_dates_unique":
            final_metrics["symbol_date_count"]
            == EXPECTED_SELECTED_WINNERS,
        "final_complete_count_exact":
            final_metrics["complete_count"]
            == EXPECTED_FINAL_COMPLETE,
        "final_noncomplete_count_exact":
            final_metrics["noncomplete_count"]
            == EXPECTED_FINAL_NONCOMPLETE,
        "original_complete_count_preserved":
            final_metrics["original_complete_source_count"]
            == EXPECTED_ORIGINAL_COMPLETE,
        "locked_recovery_count_preserved":
            final_metrics["locked_recovery_source_count"]
            == EXPECTED_LOCKED_RECOVERY_COMPLETE,
        "held_backfill_count_exact":
            final_metrics["held_backfill_source_count"]
            == EXPECTED_HELD_BACKFILL_COMPLETE,
        "held_backfill_applied_count_exact":
            final_metrics[
                "held_backfill_merge_applied_count"
            ]
            == EXPECTED_HELD_BACKFILL_COMPLETE,
        "same_expiration_complete_count_exact":
            final_metrics[
                "same_expiration_complete_count"
            ]
            == EXPECTED_FINAL_SAME_COMPLETE,
        "multi_expiration_complete_count_exact":
            final_metrics[
                "multi_expiration_complete_count"
            ]
            == EXPECTED_FINAL_MULTI_COMPLETE,
        "complete_economics_valid":
            final_metrics[
                "invalid_complete_economics_count"
            ]
            == 0,
        "noncomplete_not_assigned_zero_pnl":
            final_metrics["noncomplete_zero_pnl_count"]
            == 0,
        "unaffected_rows_preserved_source_to_merge":
            unaffected_source_to_merged == 0,
        "unaffected_rows_preserved_merge_to_source":
            unaffected_merged_to_source == 0,
        "new_payload_exact_source_to_merge":
            payload_source_to_merged == 0,
        "new_payload_exact_merge_to_source":
            payload_merged_to_source == 0,
        "selection_identity_preserved_source_to_merge":
            preserve_source_to_merged == 0,
        "selection_identity_preserved_merge_to_source":
            preserve_merged_to_source == 0,
        "canonical_outcome_stream_not_mutated": True,
        "canonical_quote_warehouse_not_mutated": True,
        "portfolio_replay_not_performed": True,
        "expectancy_training_not_performed": True,
        "lower_rank_backfill_not_performed": True,
        "capital_reallocation_not_performed": True,
        "promotion_or_commit_not_performed": True,
    }
    failed_checks = sorted(
        key for key, passed in checks.items() if not passed
    )
    blockers = [
        f"failed_check:{key}"
        for key in failed_checks
    ]

    state_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "shadow_merge_state_counts.csv"
    )
    year_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "shadow_merge_coverage_by_year.csv"
    )
    cohort_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "shadow_merge_complete_cohort_economics.csv"
    )
    write_csv(state_path, state_rows)
    write_csv(year_path, by_year_rows)
    write_csv(cohort_path, cohort_rows)

    summary = {
        "adapter_type":
            "grouped_selected_held_contract_backfill_"
            "shadow_merge_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": 3,
        "warnings": [
            (
                "The 1,279 held-contract outcomes have negative "
                "average realized economics and must not be "
                "treated as a favorable recovery cohort."
            ),
            (
                "The remaining 725 selected winners stay explicit "
                "noncomplete decisions."
            ),
            (
                "Any portfolio replay must report 89.860% observed "
                "outcome coverage and prohibit lower-rank backfill "
                "or capital reallocation after missing outcomes."
            ),
        ],
        "checks": checks,
        "inputs": {
            "base_summary_path":
                str(inputs["base_summary_path"]),
            "base_summary_sha256":
                sha256(inputs["base_summary_path"]),
            "base_stream_path":
                str(inputs["base_stream_path"]),
            "base_stream_sha256":
                sha256(inputs["base_stream_path"]),
            "recompute_summary_path":
                str(inputs["recompute_summary_path"]),
            "recompute_summary_sha256":
                sha256(inputs["recompute_summary_path"]),
            "recomputed_outcomes_path":
                str(inputs["recomputed_outcomes_path"]),
            "recomputed_outcomes_sha256":
                sha256(inputs["recomputed_outcomes_path"]),
            "recomputed_lineage_path":
                str(inputs["recomputed_lineage_path"]),
            "recomputed_lineage_sha256":
                sha256(inputs["recomputed_lineage_path"]),
        },
        "merge_contract": {
            "merge_policy_id": MERGE_POLICY_ID,
            "base_selected_winner_ids_changed": False,
            "base_selected_winner_order_changed": False,
            "new_outcomes_replace_only_previously_noncomplete":
                True,
            "selection_identity_columns_preserved":
                sorted(SELECTION_PRESERVE_COLUMNS),
            "new_outcome_payload_merged_exactly": True,
            "unaffected_rows_preserved_exactly": True,
            "remaining_noncomplete_rows_retained": True,
            "remaining_noncomplete_rows_assigned_zero_pnl":
                False,
            "lower_rank_backfill_allowed": False,
            "capital_reallocation_after_missing_outcome":
                False,
            "canonical_mutation_policy": "none",
        },
        "source_metrics": {
            key: value
            for key, value in source_metrics.items()
            if not key.endswith("_columns")
        },
        "merge_schema": {
            "replaceable_overlap_columns":
                replaceable_columns,
            "newly_appended_outcome_columns":
                new_columns,
            "preserved_selection_columns":
                sorted(SELECTION_PRESERVE_COLUMNS),
        },
        "metrics": final_metrics,
        "difference_metrics": {
            "unaffected_source_to_merged":
                unaffected_source_to_merged,
            "unaffected_merged_to_source":
                unaffected_merged_to_source,
            "new_payload_source_to_merged":
                payload_source_to_merged,
            "new_payload_merged_to_source":
                payload_merged_to_source,
            "selection_identity_source_to_merged":
                preserve_source_to_merged,
            "selection_identity_merged_to_source":
                preserve_merged_to_source,
        },
        "coverage": {
            "complete_selected_winner_count":
                EXPECTED_FINAL_COMPLETE,
            "complete_selected_winner_fraction":
                EXPECTED_FINAL_COMPLETE_FRACTION,
            "remaining_noncomplete_selected_winner_count":
                EXPECTED_FINAL_NONCOMPLETE,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "shadow_stream_path": str(stream_path),
            "shadow_stream_sha256": sha256(stream_path),
            "shadow_stream_bytes":
                stream_path.stat().st_size,
        },
        "paths": {
            "state_counts": str(state_path),
            "coverage_by_year": str(year_path),
            "complete_cohort_economics": str(cohort_path),
        },
        "assessment": {
            "shadow_merge_complete": not blockers,
            "bounded_observed_outcome_portfolio_replay_authorized":
                not blockers,
            "portfolio_replay_scope":
                (
                    "6,425 complete selected winners only; retain "
                    "725 noncomplete selected decisions as explicit "
                    "skips"
                ),
            "observed_outcome_coverage_must_be_reported":
                EXPECTED_FINAL_COMPLETE_FRACTION,
            "complete_decision_stream_performance_claim_authorized":
                False,
            "lower_rank_backfill_authorized": False,
            "capital_reallocation_after_missing_outcome_authorized":
                False,
            "probability_scaled_position_sizing_authorized":
                False,
            "expectancy_training_authorized": False,
            "canonical_outcome_fill_authorized": False,
            "canonical_quote_ingestion_authorized": False,
        },
        "authorization": {
            "canonical_outcome_stream_mutated": False,
            "canonical_quote_warehouse_mutated": False,
            "shadow_merge_materialized": True,
            "portfolio_replay_performed": False,
            "expectancy_training_performed": False,
            "promotion_performed": False,
            "commit_performed": False,
        },
        "runtime_seconds": time.monotonic() - started,
    }

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_held_contract_"
          "backfill_shadow_merge_summary.json"
    )
    summary["paths"]["summary"] = str(summary_path)
    write_json(summary_path, summary)

    validation_path = output_dir / "validation.json"
    write_json(
        validation_path,
        {
            "is_ready": not blockers,
            "check_count": len(checks),
            "failed_check_count": len(failed_checks),
            "failed_checks": failed_checks,
            "checks": checks,
        },
    )

    report_path = (
        output_dir
        / "signalforge_grouped_selected_held_contract_"
          "backfill_shadow_merge_report.md"
    )
    report_path.write_text(
        "\n".join(
            [
                "# Held-contract backfill selected-winner shadow merge",
                "",
                f"- Ready: **{not blockers}**",
                f"- Blockers: **{len(blockers)}**",
                (
                    "- Complete selected winners: "
                    f"**{EXPECTED_FINAL_COMPLETE:,}/"
                    f"{EXPECTED_SELECTED_WINNERS:,} "
                    f"({EXPECTED_FINAL_COMPLETE_FRACTION:.3%})**"
                ),
                (
                    "- Remaining noncomplete selected winners: "
                    f"**{EXPECTED_FINAL_NONCOMPLETE:,}**"
                ),
                (
                    "- Newly merged held-contract outcomes: "
                    f"**{EXPECTED_HELD_BACKFILL_COMPLETE:,}**"
                ),
                "",
                "## Boundary",
                "",
                "- The merge exists only in a shadow Parquet stream.",
                "- Canonical outcomes and quotes were not changed.",
                "- Portfolio replay and expectancy training were not run.",
                "- Lower-rank backfill and capital reallocation remain prohibited.",
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    connection.close()
    return summary
