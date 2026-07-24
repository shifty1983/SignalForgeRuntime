from __future__ import annotations

import csv
import hashlib
import inspect
import json
import os
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from signalforge.backtesting import (
    all_structure_lifecycle_revised_outcome_materialization as lifecycle,
)
from signalforge.backtesting import (
    multi_expiration_native_exact_date_engine_parity as native_parity,
)
from signalforge.engines.outcomes import (
    multi_expiration_exact_date_coordinated_close as native_engine,
)

SCHEMA_VERSION = (
    "signalforge_all_structure_multi_expiration_outcome_merge_materialization.v1"
)
ARTIFACT_TYPE = (
    "signalforge_all_structure_multi_expiration_outcome_merge_materialization"
)
CACHE_ARTIFACT_TYPE = (
    "signalforge_all_structure_multi_expiration_outcome_merge_cache"
)

EXPECTED_TOTAL_ROWS = 6_023_199
EXPECTED_TOTAL_CONTROLS = 77_470

EXPECTED_BASE_COMPLETE = 2_935_220
EXPECTED_BASE_MULTI_EXPIRATION = 1_087_756
EXPECTED_BASE_MISSING_COMMON_DATE = 1_999_958
EXPECTED_BASE_RISK_MISSING = 263
EXPECTED_BASE_PRICE_KIND_FLIP = 2

EXPECTED_NATIVE_ROWS = 739_283
EXPECTED_NATIVE_COMPLETE = 738_523
EXPECTED_NATIVE_ENTRY_MIDPOINT_MISSING = 349
EXPECTED_NATIVE_RISK_MISSING = 79
EXPECTED_NATIVE_PRICE_KIND_FLIP = 332

EXPECTED_FINAL_COMPLETE = 3_673_743
EXPECTED_FINAL_MULTI_EXPIRATION = 348_473
EXPECTED_FINAL_MISSING_COMMON_DATE = 1_999_958
EXPECTED_FINAL_ENTRY_MIDPOINT_MISSING = 349
EXPECTED_FINAL_RISK_MISSING = 342
EXPECTED_FINAL_PRICE_KIND_FLIP = 334

EXPECTED_PRIOR_CLOSE_LABEL_ROWS = 346_604
EXPECTED_MULTI_EXPIRATION_LABEL_ROWS = 739_283
EXPECTED_SCHEDULED_LABEL_ROWS = 4_937_312

EXPECTED_LIFECYCLE_SUMMARY_SHA256 = (
    "c0828f3a390d8280d81b5ea7edebd08e8e200668c05ea19245f6ec8cef004b50"
)
EXPECTED_NATIVE_PARITY_SUMMARY_SHA256 = (
    "e18ae66f0be78198895582526248e056e4b1241920011bfde16890d236254cc1"
)
EXPECTED_LIFECYCLE_SOURCE_SHA256 = (
    "dd8fae28804a1efe20822a54a775dde10bd8a7208884eff24d70cb2283a2e64f"
)
EXPECTED_NATIVE_PARITY_SOURCE_SHA256 = (
    "65c7503f99cb0df743f564d2325520d63b5e3a923644e27e6f97a4c576fbc84d"
)
EXPECTED_NATIVE_ENGINE_SOURCE_SHA256 = (
    "e035c05d45d539290613b0ed49501949a6e43bce51ec5d08c274fd90011913d7"
)

MULTI_EXPIRATION_POLICY_ID = (
    "multi_expiration_coordinated_close_f10_p05_s2000"
)
MULTI_EXPIRATION_LABEL_SOURCE = (
    "multi_expiration_exact_date_coordinated_close"
)


def clean(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value).strip()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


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


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def final_state_counts() -> dict[str, int]:
    return {
        "complete": EXPECTED_FINAL_COMPLETE,
        "multi_expiration_contract_only": EXPECTED_FINAL_MULTI_EXPIRATION,
        "partial_entry_midpoint_missing":
            EXPECTED_FINAL_ENTRY_MIDPOINT_MISSING,
        "partial_executable_risk_capital_missing":
            EXPECTED_FINAL_RISK_MISSING,
        "partial_execution_price_kind_flip":
            EXPECTED_FINAL_PRICE_KIND_FLIP,
        "partial_missing_target_through_forward_common_date":
            EXPECTED_FINAL_MISSING_COMMON_DATE,
    }


def _latest_ready_summary(
    repo_root: Path,
    filename: str,
    predicate,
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
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and predicate(value)
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfied the required merge contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    lifecycle_summary_path, lifecycle_summary = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_lifecycle_revised_"
        "outcome_materialization_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("materialized_row_count") or 0)
            == EXPECTED_TOTAL_ROWS
            and int((value.get("metrics") or {}).get("complete_outcome_count") or 0)
            == EXPECTED_BASE_COMPLETE
            and int(
                (value.get("metrics") or {}).get(
                    "multi_expiration_contract_only_count"
                )
                or 0
            )
            == EXPECTED_BASE_MULTI_EXPIRATION
            and int((value.get("metrics") or {}).get("missing_common_date_count") or 0)
            == EXPECTED_BASE_MISSING_COMMON_DATE
            and clean(value.get("canonical_mutation_policy")) == "none"
        ),
    )
    native_summary_path, native_summary = _latest_ready_summary(
        repo_root,
        "signalforge_multi_expiration_native_exact_date_"
        "engine_parity_summary.json",
        lambda value: (
            bool(
                (value.get("assessment") or {}).get(
                    "multi_expiration_outcome_merge_authorized"
                )
            )
            and int((value.get("metrics") or {}).get("selected_structure_count") or 0)
            == EXPECTED_NATIVE_ROWS
            and int((value.get("metrics") or {}).get("complete_outcome_count") or 0)
            == EXPECTED_NATIVE_COMPLETE
            and int((value.get("metrics") or {}).get("outcome_mismatch_count") or 0)
            == 0
            and int((value.get("metrics") or {}).get("lineage_mismatch_count") or 0)
            == 0
            and int((value.get("metrics") or {}).get("selected_date_mismatch_count") or 0)
            == 0
            and int(
                (value.get("metrics") or {}).get(
                    "at_or_after_first_expiration_count"
                )
                or 0
            )
            == 0
        ),
    )

    pinned_summaries = {
        lifecycle_summary_path: EXPECTED_LIFECYCLE_SUMMARY_SHA256,
        native_summary_path: EXPECTED_NATIVE_PARITY_SUMMARY_SHA256,
    }
    for path, expected_hash in pinned_summaries.items():
        actual_hash = sha256(path)
        if actual_hash != expected_hash:
            raise ValueError(
                f"Pinned summary changed: {path}\n"
                f"Expected: {expected_hash}\nActual:   {actual_hash}"
            )

    lifecycle_glob = clean(
        (lifecycle_summary.get("cache") or {}).get("parquet_glob")
    )
    native_outcome_path = Path(
        clean((native_summary.get("cache") or {}).get("native_outcome_path"))
    )
    native_outcome_hash = clean(
        (native_summary.get("cache") or {}).get("native_outcome_sha256")
    )
    if not lifecycle_glob:
        raise ValueError(
            "Lifecycle-revised materialization did not provide parquet_glob."
        )
    if not native_outcome_path.is_file():
        raise FileNotFoundError(
            f"Native multi-expiration outcomes are missing: {native_outcome_path}"
        )
    if (
        not native_outcome_hash
        or sha256(native_outcome_path) != native_outcome_hash
    ):
        raise ValueError(
            "Native multi-expiration outcome Parquet hash does not match "
            "the parity summary."
        )

    source_contracts = {
        Path(inspect.getsourcefile(lifecycle) or ""):
            EXPECTED_LIFECYCLE_SOURCE_SHA256,
        Path(inspect.getsourcefile(native_parity) or ""):
            EXPECTED_NATIVE_PARITY_SOURCE_SHA256,
        Path(inspect.getsourcefile(native_engine) or ""):
            EXPECTED_NATIVE_ENGINE_SOURCE_SHA256,
    }
    for path, expected_hash in source_contracts.items():
        if not path.is_file():
            raise FileNotFoundError(
                f"Required installed source is missing: {path}"
            )
        actual_hash = sha256(path)
        if actual_hash != expected_hash:
            raise ValueError(
                f"Installed source changed: {path}\n"
                f"Expected: {expected_hash}\nActual:   {actual_hash}"
            )

    return {
        "lifecycle_summary_path": lifecycle_summary_path,
        "lifecycle_summary": lifecycle_summary,
        "lifecycle_parquet_glob": lifecycle_glob.replace("\\", "/"),
        "native_summary_path": native_summary_path,
        "native_summary": native_summary,
        "native_outcome_path": native_outcome_path,
        "lifecycle_source":
            Path(inspect.getsourcefile(lifecycle) or ""),
        "native_parity_source":
            Path(inspect.getsourcefile(native_parity) or ""),
        "native_engine_source":
            Path(inspect.getsourcefile(native_engine) or ""),
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "multi_expiration_policy_id": MULTI_EXPIRATION_POLICY_ID,
        "multi_expiration_label_source": MULTI_EXPIRATION_LABEL_SOURCE,
        "lifecycle_summary_sha256":
            sha256(inputs["lifecycle_summary_path"]),
        "native_summary_sha256":
            sha256(inputs["native_summary_path"]),
        "native_outcome_sha256":
            sha256(inputs["native_outcome_path"]),
        "lifecycle_source_sha256":
            sha256(inputs["lifecycle_source"]),
        "native_parity_source_sha256":
            sha256(inputs["native_parity_source"]),
        "native_engine_source_sha256":
            sha256(inputs["native_engine_source"]),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()[:24]


def partition_path(cache_root: Path, decision_year: int) -> Path:
    return (
        cache_root
        / "parquet"
        / "outcomes"
        / f"decision_year={int(decision_year)}"
        / "part-00000.parquet"
    )


def checkpoint_path(cache_root: Path) -> Path:
    return (
        cache_root
        / "signalforge_multi_expiration_merged_outcome_checkpoint.json"
    )


def load_checkpoint(
    *,
    cache_root: Path,
    cache_key: str,
    inputs: Mapping[str, Any],
) -> dict[str, Any]:
    path = checkpoint_path(cache_root)
    if path.is_file():
        value = read_json(path)
        if clean(value.get("cache_key")) != cache_key:
            raise ValueError(f"Checkpoint cache key mismatch: {path}")
        if not isinstance(value.get("partitions"), dict):
            raise ValueError(f"Checkpoint partitions payload is invalid: {path}")
        return value

    value = {
        "artifact_type": CACHE_ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "cache_key": cache_key,
        "created_utc": utc_stamp(),
        "updated_utc": utc_stamp(),
        "inputs": {
            "lifecycle_summary_sha256":
                sha256(inputs["lifecycle_summary_path"]),
            "native_summary_sha256":
                sha256(inputs["native_summary_path"]),
            "native_outcome_sha256":
                sha256(inputs["native_outcome_path"]),
        },
        "partitions": {},
        "canonical_mutation_policy": "none",
        "expectancy_rebuilt": False,
        "grouped_selection_run": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json(path, value)
    return value


def partition_valid(
    cache_root: Path,
    entry: Mapping[str, Any],
    expected_rows: int,
) -> bool:
    if clean(entry.get("state")) != "complete":
        return False
    relative_path = clean(entry.get("relative_path"))
    if not relative_path:
        return False
    path = cache_root / relative_path
    if not path.is_file():
        return False
    return (
        int(entry.get("row_count") or -1) == expected_rows
        and int(entry.get("bytes") or -1) == path.stat().st_size
        and clean(entry.get("sha256")) == sha256(path)
    )


def _open_connection(
    *,
    inputs: Mapping[str, Any],
    temp_directory: Path,
    threads: int,
    memory_limit: str,
) -> Any:
    import duckdb

    temp_directory.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect()
    connection.execute(f"PRAGMA threads={max(1, int(threads))}")
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA memory_limit={sql_literal(memory_limit)}")
    connection.execute(
        f"PRAGMA temp_directory={sql_literal(temp_directory.as_posix())}"
    )
    connection.execute(
        f"""
        CREATE VIEW lifecycle_outcomes AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["lifecycle_parquet_glob"])},
               hive_partitioning=true
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW native_multi_expiration_outcomes AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["native_outcome_path"].as_posix())}
          )
        """
    )
    return connection


def _relation_columns(connection: Any, relation: str) -> list[str]:
    return [
        clean(row[0])
        for row in connection.execute(
            f"DESCRIBE {quote_identifier(relation)}"
        ).fetchall()
    ]


def _column_projection(
    columns: Sequence[str],
    alias: str,
) -> str:
    return ", ".join(
        f"{alias}.{quote_identifier(column)}"
        for column in columns
    )


def _difference_count(
    connection: Any,
    *,
    left_sql: str,
    right_sql: str,
) -> int:
    return int(
        connection.execute(
            f"SELECT COUNT(*) FROM (({left_sql}) EXCEPT ({right_sql}))"
        ).fetchone()[0]
    )


def native_merge_projection(
    native_columns: Sequence[str],
) -> str:
    if "outcome_label_source" in set(native_columns):
        return (
            "n.* REPLACE("
            f"{sql_literal(MULTI_EXPIRATION_LABEL_SOURCE)} "
            "AS outcome_label_source)"
        )
    return (
        "n.*, "
        f"{sql_literal(MULTI_EXPIRATION_LABEL_SOURCE)} "
        "AS outcome_label_source"
    )


def merge_union_sql(
    *,
    native_columns: Sequence[str],
    decision_year: int | None = None,
) -> str:
    year_filter_native = ""
    year_filter_lifecycle = ""
    if decision_year is not None:
        year_filter_native = (
            "WHERE CAST(n.decision_year AS INTEGER)="
            f"{int(decision_year)}"
        )
        year_filter_lifecycle = (
            "WHERE CAST(b.decision_year AS INTEGER)="
            f"{int(decision_year)} AND "
        )
    else:
        year_filter_lifecycle = "WHERE "

    return f"""
        SELECT {native_merge_projection(native_columns)}
          FROM native_multi_expiration_outcomes n
          {year_filter_native}
        UNION ALL BY NAME
        SELECT b.*
          FROM lifecycle_outcomes b
         {year_filter_lifecycle}
           NOT EXISTS (
               SELECT 1
                 FROM native_multi_expiration_outcomes n
                WHERE n.structure_id=b.structure_id
           )
    """


def _write_partition(
    *,
    connection: Any,
    cache_root: Path,
    decision_year: int,
    expected_rows: int,
    native_columns: Sequence[str],
) -> dict[str, Any]:
    started = time.monotonic()
    destination = partition_path(cache_root, decision_year)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name("part-00000.tmp.parquet")
    if temporary.exists():
        temporary.unlink()

    union_sql = merge_union_sql(
        native_columns=native_columns,
        decision_year=decision_year,
    )
    row_count = int(
        connection.execute(
            f"SELECT COUNT(*) FROM ({union_sql})"
        ).fetchone()[0]
    )
    if row_count != expected_rows:
        raise ValueError(
            f"Decision year {decision_year} merged rows changed: "
            f"expected {expected_rows}, found {row_count}"
        )

    connection.execute(
        f"""
        COPY (
            SELECT * EXCLUDE(decision_year)
              FROM ({union_sql})
             ORDER BY structure_id
        )
        TO {sql_literal(temporary.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """
    )
    os.replace(temporary, destination)

    state_rows = connection.execute(
        f"""
        SELECT data_state,COUNT(*)::BIGINT
          FROM ({union_sql})
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    return {
        "state": "complete",
        "decision_year": int(decision_year),
        "row_count": row_count,
        "state_counts": {
            clean(state): int(count)
            for state, count in state_rows
        },
        "bytes": destination.stat().st_size,
        "sha256": sha256(destination),
        "runtime_seconds": time.monotonic() - started,
        "relative_path": str(destination.relative_to(cache_root)),
        "completed_utc": utc_stamp(),
    }


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [
        dict(zip(columns, row))
        for row in cursor.fetchall()
    ]


def run_materialization(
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
    cache_key = build_cache_key(inputs)
    cache_root = (
        repo_root
        / "artifacts"
        / "all_structure_multi_expiration_merged_outcome_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint = load_checkpoint(
        cache_root=cache_root,
        cache_key=cache_key,
        inputs=inputs,
    )

    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    lifecycle_columns = _relation_columns(
        connection,
        "lifecycle_outcomes",
    )
    native_columns = _relation_columns(
        connection,
        "native_multi_expiration_outcomes",
    )

    source_counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM lifecycle_outcomes)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM lifecycle_outcomes)::BIGINT,
          (SELECT COUNT(*) FROM native_multi_expiration_outcomes)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM native_multi_expiration_outcomes)::BIGINT,
          (SELECT COUNT(*)
             FROM lifecycle_outcomes b
             JOIN native_multi_expiration_outcomes n USING (structure_id))
             ::BIGINT,
          (SELECT COUNT(*)
             FROM lifecycle_outcomes b
             JOIN native_multi_expiration_outcomes n USING (structure_id)
            WHERE b.data_state<>'multi_expiration_contract_only')::BIGINT,
          (SELECT COUNT(*)
             FROM lifecycle_outcomes b
             JOIN native_multi_expiration_outcomes n USING (structure_id)
            WHERE b.is_current_control IS DISTINCT FROM
                  n.is_current_control)::BIGINT
        """
    ).fetchone()

    native_state_counts = {
        clean(state): int(count)
        for state, count in connection.execute(
            """
            SELECT data_state,COUNT(*)::BIGINT
              FROM native_multi_expiration_outcomes
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    native_validity = connection.execute(
        """
        SELECT
          SUM(
            CASE WHEN lifecycle_policy_id<>?
                 THEN 1 ELSE 0 END
          )::BIGINT,
          SUM(
            CASE WHEN selected_exit_date<>
                       prespecified_coordinated_close_date
                 THEN 1 ELSE 0 END
          )::BIGINT,
          SUM(
            CASE WHEN selected_exit_date>=
                       original_earliest_expiration
                 THEN 1 ELSE 0 END
          )::BIGINT,
          SUM(
            CASE WHEN data_state='complete' AND (
                 selected_exit_date IS NULL
                 OR entry_net_executable_debit IS NULL
                 OR exit_strategy_executable_value IS NULL
                 OR round_trip_fees_per_contract_dollars IS NULL
                 OR net_pnl_per_contract_dollars IS NULL
                 OR executable_risk_capital_per_contract_dollars IS NULL
                 OR executable_risk_capital_per_contract_dollars<=0
                 OR net_executable_adjusted_return IS NULL
                 OR NOT isfinite(net_pnl_per_contract_dollars)
                 OR NOT isfinite(
                     executable_risk_capital_per_contract_dollars
                 )
                 OR NOT isfinite(net_executable_adjusted_return)
               )
                 THEN 1 ELSE 0 END
          )::BIGINT
          FROM native_multi_expiration_outcomes
        """,
        [MULTI_EXPIRATION_POLICY_ID],
    ).fetchone()

    year_counts = {
        int(year): int(count)
        for year, count in connection.execute(
            """
            SELECT CAST(decision_year AS INTEGER),COUNT(*)::BIGINT
              FROM lifecycle_outcomes
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    if sum(year_counts.values()) != EXPECTED_TOTAL_ROWS:
        raise ValueError(
            "Lifecycle year counts do not total "
            f"{EXPECTED_TOTAL_ROWS}: {year_counts}"
        )

    print(
        f"[cache] key={cache_key} root={cache_root}",
        flush=True,
    )
    print(
        f"[inputs] lifecycle={int(source_counts[0]):,} "
        f"native_multi_expiration={int(source_counts[2]):,}",
        flush=True,
    )

    partition_rows: list[dict[str, Any]] = []
    built = 0
    resumed = 0
    for index, (decision_year, expected_rows) in enumerate(
        year_counts.items(),
        start=1,
    ):
        existing = (
            (checkpoint.get("partitions") or {}).get(str(decision_year))
            or {}
        )
        if partition_valid(cache_root, existing, expected_rows):
            partition_rows.append(dict(existing))
            resumed += 1
            print(
                f"[partition {index}/{len(year_counts)}] "
                f"year={decision_year} resume rows={expected_rows:,}",
                flush=True,
            )
            continue

        print(
            f"[partition {index}/{len(year_counts)}] "
            f"year={decision_year} build rows={expected_rows:,}",
            flush=True,
        )
        entry = _write_partition(
            connection=connection,
            cache_root=cache_root,
            decision_year=decision_year,
            expected_rows=expected_rows,
            native_columns=native_columns,
        )
        checkpoint.setdefault("partitions", {})[
            str(decision_year)
        ] = entry
        checkpoint["updated_utc"] = utc_stamp()
        write_json(checkpoint_path(cache_root), checkpoint)
        partition_rows.append(entry)
        built += 1
        print(
            f"[partition {index}/{len(year_counts)}] "
            f"year={decision_year} complete "
            f"seconds={entry['runtime_seconds']:.3f}",
            flush=True,
        )

    merged_glob = (
        cache_root
        / "parquet"
        / "outcomes"
        / "decision_year=*"
        / "*.parquet"
    ).as_posix()
    connection.execute(
        f"""
        CREATE VIEW merged_outcomes AS
        SELECT *
          FROM read_parquet(
               {sql_literal(merged_glob)},
               hive_partitioning=true
          )
        """
    )

    print(
        "[validate] reconciling native multi-expiration merge",
        flush=True,
    )
    merged_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN is_current_control
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state=
                              'multi_expiration_contract_only'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state=
                              'partial_missing_target_through_forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state=
                              'partial_entry_midpoint_missing'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state=
                              'partial_executable_risk_capital_missing'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state=
                              'partial_execution_price_kind_flip'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_label_source=
                              'prespecified_prior_close'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_label_source=
                              'scheduled_close_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_label_source=?
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='complete' AND (
                         selected_exit_date IS NULL
                         OR entry_net_executable_debit IS NULL
                         OR exit_strategy_executable_value IS NULL
                         OR round_trip_fees_per_contract_dollars IS NULL
                         OR net_pnl_per_contract_dollars IS NULL
                         OR executable_risk_capital_per_contract_dollars IS NULL
                         OR executable_risk_capital_per_contract_dollars<=0
                         OR net_executable_adjusted_return IS NULL
                         OR NOT isfinite(net_pnl_per_contract_dollars)
                         OR NOT isfinite(
                             executable_risk_capital_per_contract_dollars
                         )
                         OR NOT isfinite(net_executable_adjusted_return)
                       )
                        THEN 1 ELSE 0 END)::BIGINT
          FROM merged_outcomes
        """,
        [MULTI_EXPIRATION_LABEL_SOURCE],
    ).fetchone()

    lifecycle_projection_merged = _column_projection(
        lifecycle_columns,
        "m",
    )
    lifecycle_projection_base = _column_projection(
        lifecycle_columns,
        "b",
    )
    native_projection_merged = _column_projection(
        native_columns,
        "m",
    )
    native_projection_native = _column_projection(
        native_columns,
        "n",
    )

    base_nonselected_forward = _difference_count(
        connection,
        left_sql=(
            f"SELECT {lifecycle_projection_merged} "
            "FROM merged_outcomes m "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM native_multi_expiration_outcomes n "
            "WHERE n.structure_id=m.structure_id)"
        ),
        right_sql=(
            f"SELECT {lifecycle_projection_base} "
            "FROM lifecycle_outcomes b "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM native_multi_expiration_outcomes n "
            "WHERE n.structure_id=b.structure_id)"
        ),
    )
    base_nonselected_reverse = _difference_count(
        connection,
        left_sql=(
            f"SELECT {lifecycle_projection_base} "
            "FROM lifecycle_outcomes b "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM native_multi_expiration_outcomes n "
            "WHERE n.structure_id=b.structure_id)"
        ),
        right_sql=(
            f"SELECT {lifecycle_projection_merged} "
            "FROM merged_outcomes m "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM native_multi_expiration_outcomes n "
            "WHERE n.structure_id=m.structure_id)"
        ),
    )
    native_forward = _difference_count(
        connection,
        left_sql=(
            f"SELECT {native_projection_merged} "
            "FROM merged_outcomes m "
            "JOIN native_multi_expiration_outcomes n "
            "USING (structure_id)"
        ),
        right_sql=(
            f"SELECT {native_projection_native} "
            "FROM native_multi_expiration_outcomes n"
        ),
    )
    native_reverse = _difference_count(
        connection,
        left_sql=(
            f"SELECT {native_projection_native} "
            "FROM native_multi_expiration_outcomes n"
        ),
        right_sql=(
            f"SELECT {native_projection_merged} "
            "FROM merged_outcomes m "
            "JOIN native_multi_expiration_outcomes n "
            "USING (structure_id)"
        ),
    )
    base_complete_forward = _difference_count(
        connection,
        left_sql=(
            f"SELECT {lifecycle_projection_merged} "
            "FROM merged_outcomes m "
            "WHERE m.structure_id IN ("
            "SELECT structure_id FROM lifecycle_outcomes "
            "WHERE data_state='complete')"
        ),
        right_sql=(
            f"SELECT {lifecycle_projection_base} "
            "FROM lifecycle_outcomes b "
            "WHERE data_state='complete'"
        ),
    )
    base_complete_reverse = _difference_count(
        connection,
        left_sql=(
            f"SELECT {lifecycle_projection_base} "
            "FROM lifecycle_outcomes b "
            "WHERE data_state='complete'"
        ),
        right_sql=(
            f"SELECT {lifecycle_projection_merged} "
            "FROM merged_outcomes m "
            "WHERE m.structure_id IN ("
            "SELECT structure_id FROM lifecycle_outcomes "
            "WHERE data_state='complete')"
        ),
    )

    observed_state_counts = {
        clean(state): int(count)
        for state, count in connection.execute(
            """
            SELECT data_state,COUNT(*)::BIGINT
              FROM merged_outcomes
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    expected_states = final_state_counts()

    expected_native_states = {
        "complete": EXPECTED_NATIVE_COMPLETE,
        "partial_entry_midpoint_missing":
            EXPECTED_NATIVE_ENTRY_MIDPOINT_MISSING,
        "partial_executable_risk_capital_missing":
            EXPECTED_NATIVE_RISK_MISSING,
        "partial_execution_price_kind_flip":
            EXPECTED_NATIVE_PRICE_KIND_FLIP,
    }

    checks = {
        "lifecycle_rows_exact":
            int(source_counts[0]) == EXPECTED_TOTAL_ROWS,
        "lifecycle_ids_unique":
            int(source_counts[1]) == EXPECTED_TOTAL_ROWS,
        "native_rows_exact":
            int(source_counts[2]) == EXPECTED_NATIVE_ROWS,
        "native_ids_unique":
            int(source_counts[3]) == EXPECTED_NATIVE_ROWS,
        "native_ids_all_overlap":
            int(source_counts[4]) == EXPECTED_NATIVE_ROWS,
        "native_ids_replace_only_contract_only":
            int(source_counts[5] or 0) == 0,
        "candidate_type_unchanged_on_replaced_rows":
            int(source_counts[6] or 0) == 0,
        "native_state_counts_exact":
            native_state_counts == expected_native_states,
        "native_policy_id_exact":
            int(native_validity[0] or 0) == 0,
        "native_selected_dates_exact":
            int(native_validity[1] or 0) == 0,
        "native_strict_pre_expiration":
            int(native_validity[2] or 0) == 0,
        "native_complete_economics_valid":
            int(native_validity[3] or 0) == 0,
        "merged_rows_exact":
            int(merged_counts[0]) == EXPECTED_TOTAL_ROWS,
        "merged_ids_unique":
            int(merged_counts[1]) == EXPECTED_TOTAL_ROWS,
        "merged_controls_exact":
            int(merged_counts[2]) == EXPECTED_TOTAL_CONTROLS,
        "merged_complete_exact":
            int(merged_counts[3]) == EXPECTED_FINAL_COMPLETE,
        "merged_multi_expiration_exact":
            int(merged_counts[4]) == EXPECTED_FINAL_MULTI_EXPIRATION,
        "merged_missing_common_date_exact":
            int(merged_counts[5]) == EXPECTED_FINAL_MISSING_COMMON_DATE,
        "merged_entry_midpoint_missing_exact":
            int(merged_counts[6])
            == EXPECTED_FINAL_ENTRY_MIDPOINT_MISSING,
        "merged_risk_missing_exact":
            int(merged_counts[7]) == EXPECTED_FINAL_RISK_MISSING,
        "merged_price_kind_flip_exact":
            int(merged_counts[8]) == EXPECTED_FINAL_PRICE_KIND_FLIP,
        "prior_close_label_source_exact":
            int(merged_counts[9]) == EXPECTED_PRIOR_CLOSE_LABEL_ROWS,
        "scheduled_label_source_exact":
            int(merged_counts[10]) == EXPECTED_SCHEDULED_LABEL_ROWS,
        "multi_expiration_label_source_exact":
            int(merged_counts[11])
            == EXPECTED_MULTI_EXPIRATION_LABEL_ROWS,
        "complete_economics_valid":
            int(merged_counts[12] or 0) == 0,
        "base_nonselected_forward_difference_zero":
            base_nonselected_forward == 0,
        "base_nonselected_reverse_difference_zero":
            base_nonselected_reverse == 0,
        "native_forward_difference_zero":
            native_forward == 0,
        "native_reverse_difference_zero":
            native_reverse == 0,
        "base_complete_forward_difference_zero":
            base_complete_forward == 0,
        "base_complete_reverse_difference_zero":
            base_complete_reverse == 0,
        "state_counts_exact":
            observed_state_counts == expected_states,
        "partition_rows_exact":
            sum(int(row["row_count"]) for row in partition_rows)
            == EXPECTED_TOTAL_ROWS,
        "canonical_mutation_not_performed": True,
        "expectancy_not_rebuilt": True,
        "grouped_selection_not_run": True,
        "promotion_not_performed": True,
    }
    blockers = [
        name
        for name, passed in checks.items()
        if not passed
    ]

    state_counts_path = (
        output_dir
        / "signalforge_multi_expiration_merged_outcome_state_counts.csv"
    )
    write_csv(
        state_counts_path,
        [
            {
                "data_state": state,
                "row_count": count,
                "fraction_of_all_structures":
                    count / EXPECTED_TOTAL_ROWS,
            }
            for state, count in sorted(
                observed_state_counts.items()
            )
        ],
    )

    transition_path = (
        output_dir
        / "signalforge_multi_expiration_merged_outcome_state_transition.csv"
    )
    write_csv(
        transition_path,
        _query_dicts(
            connection,
            """
            SELECT b.data_state AS prior_data_state,
                   m.data_state AS merged_data_state,
                   m.outcome_label_source,
                   COUNT(*)::BIGINT AS structure_count
              FROM lifecycle_outcomes b
              JOIN merged_outcomes m USING (structure_id)
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    candidate_type_path = (
        output_dir
        / "signalforge_multi_expiration_merged_outcome_by_candidate_type.csv"
    )
    write_csv(
        candidate_type_path,
        _query_dicts(
            connection,
            """
            SELECT CASE WHEN is_current_control
                        THEN 'current_control'
                        ELSE 'expanded_alternative'
                   END AS candidate_type,
                   outcome_label_source,
                   data_state,
                   COUNT(*)::BIGINT AS structure_count
              FROM merged_outcomes
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    policy_year_path = (
        output_dir
        / "signalforge_multi_expiration_outcome_by_year.csv"
    )
    write_csv(
        policy_year_path,
        _query_dicts(
            connection,
            f"""
            SELECT decision_year,
                   exact_date_provenance_mode,
                   data_state,
                   COUNT(*)::BIGINT AS structure_count,
                   AVG(
                       CASE WHEN data_state='complete'
                            THEN net_executable_adjusted_return END
                   ) AS average_adjusted_return,
                   MEDIAN(
                       CASE WHEN data_state='complete'
                            THEN net_executable_adjusted_return END
                   ) AS median_adjusted_return,
                   SUM(
                       CASE WHEN data_state='complete'
                                  AND net_pnl_per_contract_dollars>0
                            THEN 1 ELSE 0 END
                   )*1.0/
                   NULLIF(
                       SUM(
                           CASE WHEN data_state='complete'
                                THEN 1 ELSE 0 END
                       ),
                       0
                   ) AS positive_outcome_fraction
              FROM merged_outcomes
             WHERE outcome_label_source=
                   {sql_literal(MULTI_EXPIRATION_LABEL_SOURCE)}
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    partition_manifest_path = (
        output_dir
        / "signalforge_multi_expiration_merged_outcome_partition_manifest.csv"
    )
    write_csv(partition_manifest_path, partition_rows)

    checkpoint_snapshot_path = (
        output_dir
        / "signalforge_multi_expiration_merged_outcome_checkpoint_snapshot.json"
    )
    write_json(checkpoint_snapshot_path, checkpoint)

    success_path = cache_root / "_SUCCESS.json"
    summary_path = (
        output_dir
        / "signalforge_all_structure_multi_expiration_"
        "outcome_merge_materialization_summary.json"
    )
    summary = {
        "adapter_type":
            "all_structure_multi_expiration_outcome_merge_materialization_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract":
            "all_structure_multi_expiration_outcome_merge_materialization",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "lifecycle_summary_path":
                str(inputs["lifecycle_summary_path"]),
            "lifecycle_summary_sha256":
                sha256(inputs["lifecycle_summary_path"]),
            "lifecycle_parquet_glob":
                inputs["lifecycle_parquet_glob"],
            "native_summary_path":
                str(inputs["native_summary_path"]),
            "native_summary_sha256":
                sha256(inputs["native_summary_path"]),
            "native_outcome_path":
                str(inputs["native_outcome_path"]),
            "native_outcome_sha256":
                sha256(inputs["native_outcome_path"]),
            "lifecycle_source_sha256":
                sha256(inputs["lifecycle_source"]),
            "native_parity_source_sha256":
                sha256(inputs["native_parity_source"]),
            "native_engine_source_sha256":
                sha256(inputs["native_engine_source"]),
        },
        "policy_contract": {
            "same_expiration_base_policy":
                "scheduled_close_common_date plus bounded prior close",
            "multi_expiration_policy_id":
                MULTI_EXPIRATION_POLICY_ID,
            "multi_expiration_label_source":
                MULTI_EXPIRATION_LABEL_SOURCE,
            "selected_date":
                "prespecified coordinated close only",
            "strict_pre_expiration_boundary": True,
            "cross_layer_provenance_policy_id":
                "per_leg_layer_id_priority_exact_date",
            "native_outcomes_merged_exactly": True,
            "base_nonselected_rows_preserved_exactly": True,
            "base_complete_rows_preserved_exactly": True,
            "remaining_unrecovered_multi_expiration_rows_retained":
                True,
            "future_profitability_used_to_select_policy": False,
            "policy_promoted_to_canonical": False,
        },
        "metrics": {
            "materialized_row_count": int(merged_counts[0]),
            "unique_structure_id_count": int(merged_counts[1]),
            "materialized_current_control_count":
                int(merged_counts[2]),
            "complete_outcome_count": int(merged_counts[3]),
            "multi_expiration_contract_only_count":
                int(merged_counts[4]),
            "missing_common_date_count": int(merged_counts[5]),
            "entry_midpoint_missing_count": int(merged_counts[6]),
            "executable_risk_capital_missing_count":
                int(merged_counts[7]),
            "execution_price_kind_flip_count":
                int(merged_counts[8]),
            "prior_close_policy_row_count": int(merged_counts[9]),
            "scheduled_close_row_count": int(merged_counts[10]),
            "multi_expiration_policy_row_count":
                int(merged_counts[11]),
            "new_multi_expiration_complete_outcome_count":
                EXPECTED_NATIVE_COMPLETE,
            "all_structure_complete_fraction":
                EXPECTED_FINAL_COMPLETE / EXPECTED_TOTAL_ROWS,
            "multi_expiration_completion_fraction":
                EXPECTED_NATIVE_COMPLETE
                / EXPECTED_BASE_MULTI_EXPIRATION,
            "complete_outcome_increase_fraction":
                EXPECTED_NATIVE_COMPLETE / EXPECTED_BASE_COMPLETE,
            "base_nonselected_forward_difference_count":
                base_nonselected_forward,
            "base_nonselected_reverse_difference_count":
                base_nonselected_reverse,
            "native_forward_difference_count": native_forward,
            "native_reverse_difference_count": native_reverse,
            "base_complete_forward_difference_count":
                base_complete_forward,
            "base_complete_reverse_difference_count":
                base_complete_reverse,
        },
        "state_counts": observed_state_counts,
        "partitioning": {
            "partition_key": "decision_year",
            "partition_count": len(year_counts),
            "expected_year_counts": year_counts,
            "built_partition_count": built,
            "resumed_partition_count": resumed,
            "checkpoint_resume_supported": True,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "parquet_glob": merged_glob,
            "checkpoint_path":
                str(checkpoint_path(cache_root)),
            "success_path": str(success_path),
        },
        "paths": {
            "summary": str(summary_path),
            "state_counts": str(state_counts_path),
            "state_transition": str(transition_path),
            "candidate_type": str(candidate_type_path),
            "multi_expiration_by_year": str(policy_year_path),
            "partition_manifest": str(partition_manifest_path),
            "checkpoint_snapshot": str(checkpoint_snapshot_path),
        },
        "assessment": {
            "label_availability_feature_rebuild_authorized":
                not blockers,
            "walk_forward_probability_feature_rebuild_authorized":
                False,
            "grouped_selection_authorized": False,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The shadow materialization preserves every prior lifecycle "
                "row except the 739,283 native multi-expiration structures, "
                "which are replaced exactly with their parity-validated "
                "exact-date coordinated-close outcomes. Remaining censored "
                "states stay explicit rather than being dropped or assigned "
                "zero returns."
            ),
        },
        "recommended_next_action": (
            "rebuild label-availability confidence features against this "
            "merged 6,023,199-row outcome universe, then relock and rebuild "
            "walk-forward probability/return features. Do not run grouped "
            "selection or expectancy training before those rebuilds pass."
            if not blockers
            else "resolve multi-expiration merge blockers before rebuilding features."
        ),
        "canonical_mutation_policy": "none",
        "outcome_materialization_performed": True,
        "outcome_merge_performed": True,
        "expectancy_rebuilt": False,
        "training_authorized": False,
        "grouped_selection_run": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    if not blockers:
        write_json(
            success_path,
            {
                "artifact_type":
                    "signalforge_all_structure_multi_expiration_"
                    "outcome_merge_materialization_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": cache_key,
                "completed_utc": utc_stamp(),
                "materialized_row_count": int(merged_counts[0]),
                "complete_outcome_count": int(merged_counts[3]),
                "multi_expiration_policy_row_count":
                    int(merged_counts[11]),
                "base_preservation_difference_count":
                    base_nonselected_forward
                    + base_nonselected_reverse,
                "native_merge_difference_count":
                    native_forward + native_reverse,
                "summary_path": str(summary_path),
                "label_availability_feature_rebuild_authorized":
                    True,
                "expectancy_rebuilt": False,
                "grouped_selection_run": False,
                "canonical_mutation_policy": "none",
                "promotion_performed": False,
                "commit_performed": False,
            },
        )

    connection.close()

    print("", flush=True)
    print(
        "--- all-structure multi-expiration outcome merge compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"materialized_row_count: {int(merged_counts[0]):,}",
        flush=True,
    )
    print(
        f"complete_outcome_count: {int(merged_counts[3]):,}",
        flush=True,
    )
    print(
        "new_multi_expiration_complete_outcome_count: "
        f"{EXPECTED_NATIVE_COMPLETE:,}",
        flush=True,
    )
    print(
        "remaining_multi_expiration_contract_only_count: "
        f"{int(merged_counts[4]):,}",
        flush=True,
    )
    print(
        "native_merge_difference_count: "
        f"{native_forward + native_reverse:,}",
        flush=True,
    )
    print(
        "base_preservation_difference_count: "
        f"{base_nonselected_forward + base_nonselected_reverse:,}",
        flush=True,
    )
    print(
        "label_availability_feature_rebuild_authorized: "
        f"{summary['assessment']['label_availability_feature_rebuild_authorized']}",
        flush=True,
    )
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
