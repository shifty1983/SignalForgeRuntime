from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "signalforge_all_structure_lifecycle_revised_outcome_materialization.v1"
ARTIFACT_TYPE = "signalforge_all_structure_lifecycle_revised_outcome_materialization"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_lifecycle_revised_outcome_cache"

EXPECTED_TOTAL_ROWS = 6_023_199
EXPECTED_TOTAL_LEGS = 17_596_253
EXPECTED_TOTAL_CONTROLS = 77_470
EXPECTED_SAME_EXPIRATION = 4_935_443
EXPECTED_MULTI_EXPIRATION = 1_087_756

EXPECTED_ORIGINAL_COMPLETE = 2_588_664
EXPECTED_ORIGINAL_MISSING_COMMON_DATE = 2_346_562
EXPECTED_ORIGINAL_RISK_MISSING = 215
EXPECTED_ORIGINAL_PRICE_KIND_FLIP = 2

EXPECTED_SELECTED_ROWS = 346_604
EXPECTED_SELECTED_COMPLETE = 346_556
EXPECTED_SELECTED_RISK_MISSING = 48
EXPECTED_SELECTED_CONTROLS = 6_755
EXPECTED_SELECTED_ALTERNATIVES = 339_849

EXPECTED_REVISED_COMPLETE = 2_935_220
EXPECTED_REVISED_MISSING_COMMON_DATE = 1_999_958
EXPECTED_REVISED_RISK_MISSING = 263
EXPECTED_REVISED_PRICE_KIND_FLIP = 2

EXPECTED_ORIGINAL_SUMMARY_SHA256 = "37594efd1b29c0aaf458d86c25e39d8f1d35a038ee4691c25cd16885df35778f"
EXPECTED_ECONOMIC_SUMMARY_SHA256 = "1912cd8a067ab98a80bd1b4986e72618028871bdadf1586de3cb7ad22d1afd4c"
EXPECTED_ORIGINAL_SOURCE_SHA256 = "7a2ae5ddd22fadf1fb1517ca37c7e5d65e1e0274fd35d98eb4b89ae7fd17a5bb"
EXPECTED_ECONOMIC_SOURCE_SHA256 = "240ebb4ca965472b576968f0012cfb8f7e5ac7b283bc688b69f63cc16934ffb7"

SELECTED_POLICY_ID = "prior_close_c05_s2000"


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


def revised_state_counts() -> dict[str, int]:
    return {
        "complete": EXPECTED_REVISED_COMPLETE,
        "multi_expiration_contract_only": EXPECTED_MULTI_EXPIRATION,
        "partial_executable_risk_capital_missing": EXPECTED_REVISED_RISK_MISSING,
        "partial_execution_price_kind_flip": EXPECTED_REVISED_PRICE_KIND_FLIP,
        "partial_missing_target_through_forward_common_date": EXPECTED_REVISED_MISSING_COMMON_DATE,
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
    raise FileNotFoundError(f"No ready {filename} satisfied the required contract.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    original_path, original = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_bulk_outcome_materialization_summary.json",
        lambda value: (
            int((value.get("metrics") or {}).get("materialized_row_count") or 0)
            == EXPECTED_TOTAL_ROWS
            and int((value.get("metrics") or {}).get("complete_outcome_count") or 0)
            == EXPECTED_ORIGINAL_COMPLETE
            and int((value.get("state_counts") or {}).get(
                "partial_missing_target_through_forward_common_date"
            ) or 0)
            == EXPECTED_ORIGINAL_MISSING_COMMON_DATE
            and int((value.get("state_counts") or {}).get(
                "partial_executable_risk_capital_missing"
            ) or 0)
            == EXPECTED_ORIGINAL_RISK_MISSING
            and int((value.get("state_counts") or {}).get(
                "partial_execution_price_kind_flip"
            ) or 0)
            == EXPECTED_ORIGINAL_PRICE_KIND_FLIP
            and int((value.get("metrics") or {}).get("control_mismatch_count") or 0) == 0
        ),
    )
    economic_path, economic = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_prior_close_policy_economic_preflight_summary.json",
        lambda value: (
            clean((value.get("policy_contract") or {}).get("policy_id"))
            == SELECTED_POLICY_ID
            and bool((value.get("assessment") or {}).get("rematerialization_authorized"))
            and int((value.get("metrics") or {}).get("selected_structure_count") or 0)
            == EXPECTED_SELECTED_ROWS
            and int((value.get("metrics") or {}).get("complete_outcome_count") or 0)
            == EXPECTED_SELECTED_COMPLETE
            and int((value.get("metrics") or {}).get("non_complete_selected_count") or 0)
            == EXPECTED_SELECTED_RISK_MISSING
            and int((value.get("metrics") or {}).get("original_control_mismatch_count") or 0)
            == 0
        ),
    )

    if sha256(original_path) != EXPECTED_ORIGINAL_SUMMARY_SHA256:
        raise ValueError(
            "Original all-structure materialization summary changed: "
            f"expected {EXPECTED_ORIGINAL_SUMMARY_SHA256}, found {sha256(original_path)}"
        )
    if sha256(economic_path) != EXPECTED_ECONOMIC_SUMMARY_SHA256:
        raise ValueError(
            "Economic preflight summary changed: "
            f"expected {EXPECTED_ECONOMIC_SUMMARY_SHA256}, found {sha256(economic_path)}"
        )

    original_glob = clean((original.get("cache") or {}).get("parquet_glob"))
    selected_path = Path(
        clean((economic.get("cache") or {}).get("selected_policy_outcomes_path"))
    )
    structure_cache_root = Path(
        clean((original.get("inputs") or {}).get("structure_cache_root"))
    )

    if not original_glob:
        raise ValueError("Original materialization did not provide parquet_glob.")
    if not selected_path.is_file():
        raise FileNotFoundError(f"Selected-policy outcomes are missing: {selected_path}")
    if not structure_cache_root.is_dir():
        raise FileNotFoundError(f"Structure cache is missing: {structure_cache_root}")

    original_source = (
        repo_root
        / "src/signalforge/backtesting/all_structure_bulk_outcome_materialization.py"
    )
    economic_source = (
        repo_root
        / "src/signalforge/backtesting/all_structure_prior_close_policy_economic_preflight.py"
    )
    source_contracts = {
        original_source: EXPECTED_ORIGINAL_SOURCE_SHA256,
        economic_source: EXPECTED_ECONOMIC_SOURCE_SHA256,
    }
    for path, expected_hash in source_contracts.items():
        if not path.is_file():
            raise FileNotFoundError(f"Required installed source is missing: {path}")
        actual_hash = sha256(path)
        if actual_hash != expected_hash:
            raise ValueError(
                f"Installed source changed: {path}\n"
                f"Expected: {expected_hash}\nActual:   {actual_hash}"
            )

    selected_hash = clean(
        (economic.get("cache") or {}).get("selected_policy_outcomes_sha256")
    )
    if not selected_hash or sha256(selected_path) != selected_hash:
        raise ValueError("Selected-policy outcome Parquet hash does not match its summary.")

    return {
        "original_summary_path": original_path,
        "original_summary": original,
        "original_parquet_glob": original_glob.replace("\\", "/"),
        "economic_summary_path": economic_path,
        "economic_summary": economic,
        "selected_policy_outcomes_path": selected_path,
        "structure_cache_root": structure_cache_root,
        "original_source": original_source,
        "economic_source": economic_source,
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "policy_id": SELECTED_POLICY_ID,
        "original_summary_sha256": sha256(inputs["original_summary_path"]),
        "economic_summary_sha256": sha256(inputs["economic_summary_path"]),
        "selected_policy_outcomes_sha256": sha256(inputs["selected_policy_outcomes_path"]),
        "original_source_sha256": sha256(inputs["original_source"]),
        "economic_source_sha256": sha256(inputs["economic_source"]),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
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
    return cache_root / "signalforge_lifecycle_revised_outcome_checkpoint.json"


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
            "original_summary_sha256": sha256(inputs["original_summary_path"]),
            "economic_summary_sha256": sha256(inputs["economic_summary_path"]),
            "selected_policy_outcomes_sha256": sha256(
                inputs["selected_policy_outcomes_path"]
            ),
        },
        "partitions": {},
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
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
    connection.execute(f"PRAGMA temp_directory={sql_literal(temp_directory.as_posix())}")
    connection.execute(
        f"CREATE VIEW original_outcomes AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['original_parquet_glob'])}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW selected_policy_outcomes AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['selected_policy_outcomes_path'].as_posix())})"
    )
    structure_glob = (
        inputs["structure_cache_root"]
        / "parquet"
        / "structures"
        / "**"
        / "*.parquet"
    ).as_posix()
    leg_glob = (
        inputs["structure_cache_root"]
        / "parquet"
        / "legs"
        / "**"
        / "*.parquet"
    ).as_posix()
    connection.execute(
        f"CREATE VIEW structures_all AS SELECT * FROM read_parquet("
        f"{sql_literal(structure_glob)}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW legs_all AS SELECT * FROM read_parquet("
        f"{sql_literal(leg_glob)}, hive_partitioning=true)"
    )
    return connection


def _relation_columns(connection: Any, relation: str) -> list[str]:
    return [clean(row[0]) for row in connection.execute(f"DESCRIBE {relation}").fetchall()]


def _column_projection(columns: Sequence[str], alias: str) -> str:
    return ", ".join(f"{alias}.{quote_identifier(column)}" for column in columns)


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


def _write_partition(
    *,
    connection: Any,
    cache_root: Path,
    decision_year: int,
    expected_rows: int,
) -> dict[str, Any]:
    started = time.monotonic()
    destination = partition_path(cache_root, decision_year)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name("part-00000.tmp.parquet")
    if temporary.exists():
        temporary.unlink()

    union_sql = f"""
        SELECT s.*,
               'prespecified_prior_close' AS outcome_label_source
          FROM selected_policy_outcomes s
         WHERE CAST(s.decision_year AS INTEGER)={int(decision_year)}
        UNION ALL BY NAME
        SELECT o.*,
               o.target_exit_date AS scheduled_target_exit_date,
               'scheduled_close_common_date' AS outcome_label_source
          FROM original_outcomes o
         WHERE CAST(o.decision_year AS INTEGER)={int(decision_year)}
           AND NOT EXISTS (
               SELECT 1
                 FROM selected_policy_outcomes s
                WHERE s.structure_id=o.structure_id
           )
    """
    row_count = int(
        connection.execute(f"SELECT COUNT(*) FROM ({union_sql})").fetchone()[0]
    )
    if row_count != expected_rows:
        raise ValueError(
            f"Decision year {decision_year} revised rows changed: "
            f"expected {expected_rows}, found {row_count}"
        )

    connection.execute(
        f"""
        COPY (
            SELECT * EXCLUDE(decision_year)
              FROM ({union_sql})
             ORDER BY structure_id
        ) TO {sql_literal(temporary.as_posix())}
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
        "state_counts": {clean(state): int(count) for state, count in state_rows},
        "bytes": destination.stat().st_size,
        "sha256": sha256(destination),
        "runtime_seconds": time.monotonic() - started,
        "relative_path": str(destination.relative_to(cache_root)),
        "completed_utc": utc_stamp(),
    }


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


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
        / "lifecycle_revised_outcome_cache"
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

    source_counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM original_outcomes)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id) FROM original_outcomes)::BIGINT,
          (SELECT COUNT(*) FROM structures_all)::BIGINT,
          (SELECT COUNT(*) FROM legs_all)::BIGINT,
          (SELECT COUNT(*) FROM selected_policy_outcomes)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id) FROM selected_policy_outcomes)::BIGINT
        """
    ).fetchone()
    selected_counts = connection.execute(
        """
        SELECT
          SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='partial_executable_risk_capital_missing'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN NOT is_current_control THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN lifecycle_policy_id<>? THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete'
                        AND selected_exit_date<>prespecified_prior_close_date
                   THEN 1 ELSE 0 END)::BIGINT
          FROM selected_policy_outcomes
        """,
        [SELECTED_POLICY_ID],
    ).fetchone()
    original_selected_states = {
        clean(state): int(count)
        for state, count in connection.execute(
            """
            SELECT o.data_state,COUNT(*)::BIGINT
              FROM original_outcomes o
              JOIN selected_policy_outcomes s USING (structure_id)
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }

    year_counts = {
        int(year): int(count)
        for year, count in connection.execute(
            """
            SELECT CAST(decision_year AS INTEGER),COUNT(*)::BIGINT
              FROM original_outcomes
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    if sum(year_counts.values()) != EXPECTED_TOTAL_ROWS:
        raise ValueError(f"Original year counts do not total {EXPECTED_TOTAL_ROWS}: {year_counts}")

    print(
        f"[cache] key={cache_key} root={cache_root}",
        flush=True,
    )
    print(
        f"[inputs] original={int(source_counts[0]):,} "
        f"selected_policy={int(source_counts[4]):,}",
        flush=True,
    )

    partition_rows: list[dict[str, Any]] = []
    built = 0
    resumed = 0
    for index, (decision_year, expected_rows) in enumerate(year_counts.items(), start=1):
        existing = (checkpoint.get("partitions") or {}).get(str(decision_year)) or {}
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
        )
        checkpoint.setdefault("partitions", {})[str(decision_year)] = entry
        checkpoint["updated_utc"] = utc_stamp()
        write_json(checkpoint_path(cache_root), checkpoint)
        partition_rows.append(entry)
        built += 1
        print(
            f"[partition {index}/{len(year_counts)}] year={decision_year} "
            f"complete seconds={entry['runtime_seconds']:.3f}",
            flush=True,
        )

    revised_glob = (
        cache_root
        / "parquet"
        / "outcomes"
        / "decision_year=*"
        / "*.parquet"
    ).as_posix()
    connection.execute(
        f"CREATE VIEW revised_outcomes AS SELECT * FROM read_parquet("
        f"{sql_literal(revised_glob)}, hive_partitioning=true)"
    )

    print("[validate] reconciling revised shadow materialization", flush=True)
    revised_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='multi_expiration_contract_only'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='partial_missing_target_through_forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='partial_executable_risk_capital_missing'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='partial_execution_price_kind_flip'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_label_source='prespecified_prior_close'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_label_source='scheduled_close_common_date'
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
                         OR NOT isfinite(executable_risk_capital_per_contract_dollars)
                         OR NOT isfinite(net_executable_adjusted_return)
                       ) THEN 1 ELSE 0 END)::BIGINT
          FROM revised_outcomes
        """
    ).fetchone()

    original_columns = _relation_columns(connection, "original_outcomes")
    selected_columns = _relation_columns(connection, "selected_policy_outcomes")
    original_projection_revised = _column_projection(original_columns, "r")
    original_projection_original = _column_projection(original_columns, "o")
    selected_projection_revised = _column_projection(selected_columns, "r")
    selected_projection_selected = _column_projection(selected_columns, "s")

    original_nonselected_forward = _difference_count(
        connection,
        left_sql=(
            f"SELECT {original_projection_revised} "
            "FROM revised_outcomes r "
            "WHERE NOT EXISTS (SELECT 1 FROM selected_policy_outcomes s "
            "WHERE s.structure_id=r.structure_id)"
        ),
        right_sql=(
            f"SELECT {original_projection_original} "
            "FROM original_outcomes o "
            "WHERE NOT EXISTS (SELECT 1 FROM selected_policy_outcomes s "
            "WHERE s.structure_id=o.structure_id)"
        ),
    )
    original_nonselected_reverse = _difference_count(
        connection,
        left_sql=(
            f"SELECT {original_projection_original} "
            "FROM original_outcomes o "
            "WHERE NOT EXISTS (SELECT 1 FROM selected_policy_outcomes s "
            "WHERE s.structure_id=o.structure_id)"
        ),
        right_sql=(
            f"SELECT {original_projection_revised} "
            "FROM revised_outcomes r "
            "WHERE NOT EXISTS (SELECT 1 FROM selected_policy_outcomes s "
            "WHERE s.structure_id=r.structure_id)"
        ),
    )
    selected_forward = _difference_count(
        connection,
        left_sql=(
            f"SELECT {selected_projection_revised} "
            "FROM revised_outcomes r "
            "JOIN selected_policy_outcomes s USING (structure_id)"
        ),
        right_sql=(
            f"SELECT {selected_projection_selected} "
            "FROM selected_policy_outcomes s"
        ),
    )
    selected_reverse = _difference_count(
        connection,
        left_sql=(
            f"SELECT {selected_projection_selected} "
            "FROM selected_policy_outcomes s"
        ),
        right_sql=(
            f"SELECT {selected_projection_revised} "
            "FROM revised_outcomes r "
            "JOIN selected_policy_outcomes s USING (structure_id)"
        ),
    )

    original_complete_forward = _difference_count(
        connection,
        left_sql=(
            f"SELECT {original_projection_revised} "
            "FROM revised_outcomes r "
            "WHERE r.structure_id IN "
            "(SELECT structure_id FROM original_outcomes WHERE data_state='complete')"
        ),
        right_sql=(
            f"SELECT {original_projection_original} "
            "FROM original_outcomes o WHERE data_state='complete'"
        ),
    )
    original_complete_reverse = _difference_count(
        connection,
        left_sql=(
            f"SELECT {original_projection_original} "
            "FROM original_outcomes o WHERE data_state='complete'"
        ),
        right_sql=(
            f"SELECT {original_projection_revised} "
            "FROM revised_outcomes r "
            "WHERE r.structure_id IN "
            "(SELECT structure_id FROM original_outcomes WHERE data_state='complete')"
        ),
    )

    revised_state_counts_observed = {
        clean(state): int(count)
        for state, count in connection.execute(
            """
            SELECT data_state,COUNT(*)::BIGINT
              FROM revised_outcomes
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    expected_states = revised_state_counts()

    checks = {
        "original_rows_exact": int(source_counts[0]) == EXPECTED_TOTAL_ROWS,
        "original_ids_unique": int(source_counts[1]) == EXPECTED_TOTAL_ROWS,
        "source_structure_rows_exact": int(source_counts[2]) == EXPECTED_TOTAL_ROWS,
        "source_leg_rows_exact": int(source_counts[3]) == EXPECTED_TOTAL_LEGS,
        "selected_rows_exact": int(source_counts[4]) == EXPECTED_SELECTED_ROWS,
        "selected_ids_unique": int(source_counts[5]) == EXPECTED_SELECTED_ROWS,
        "selected_complete_exact": int(selected_counts[0] or 0) == EXPECTED_SELECTED_COMPLETE,
        "selected_risk_missing_exact": int(selected_counts[1] or 0)
        == EXPECTED_SELECTED_RISK_MISSING,
        "selected_controls_exact": int(selected_counts[2] or 0)
        == EXPECTED_SELECTED_CONTROLS,
        "selected_alternatives_exact": int(selected_counts[3] or 0)
        == EXPECTED_SELECTED_ALTERNATIVES,
        "selected_policy_id_exact": int(selected_counts[4] or 0) == 0,
        "selected_exit_date_exact": int(selected_counts[5] or 0) == 0,
        "selected_rows_were_original_missing_common_date": (
            original_selected_states
            == {
                "partial_missing_target_through_forward_common_date":
                EXPECTED_SELECTED_ROWS
            }
        ),
        "revised_rows_exact": int(revised_counts[0]) == EXPECTED_TOTAL_ROWS,
        "revised_ids_unique": int(revised_counts[1]) == EXPECTED_TOTAL_ROWS,
        "revised_controls_exact": int(revised_counts[2]) == EXPECTED_TOTAL_CONTROLS,
        "revised_complete_exact": int(revised_counts[3]) == EXPECTED_REVISED_COMPLETE,
        "revised_multi_expiration_exact": int(revised_counts[4])
        == EXPECTED_MULTI_EXPIRATION,
        "revised_missing_common_date_exact": int(revised_counts[5])
        == EXPECTED_REVISED_MISSING_COMMON_DATE,
        "revised_risk_missing_exact": int(revised_counts[6])
        == EXPECTED_REVISED_RISK_MISSING,
        "revised_price_kind_flip_exact": int(revised_counts[7])
        == EXPECTED_REVISED_PRICE_KIND_FLIP,
        "prior_close_label_source_exact": int(revised_counts[8])
        == EXPECTED_SELECTED_ROWS,
        "scheduled_label_source_exact": int(revised_counts[9])
        == EXPECTED_TOTAL_ROWS - EXPECTED_SELECTED_ROWS,
        "complete_economics_valid": int(revised_counts[10] or 0) == 0,
        "original_nonselected_forward_difference_zero":
            original_nonselected_forward == 0,
        "original_nonselected_reverse_difference_zero":
            original_nonselected_reverse == 0,
        "selected_forward_difference_zero": selected_forward == 0,
        "selected_reverse_difference_zero": selected_reverse == 0,
        "original_complete_forward_difference_zero":
            original_complete_forward == 0,
        "original_complete_reverse_difference_zero":
            original_complete_reverse == 0,
        "state_counts_exact": revised_state_counts_observed == expected_states,
        "partition_rows_exact": sum(int(row["row_count"]) for row in partition_rows)
        == EXPECTED_TOTAL_ROWS,
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    state_counts_path = (
        output_dir
        / "signalforge_lifecycle_revised_outcome_state_counts.csv"
    )
    write_csv(
        state_counts_path,
        [
            {
                "data_state": state,
                "row_count": count,
                "fraction_of_all_structures": count / EXPECTED_TOTAL_ROWS,
            }
            for state, count in sorted(revised_state_counts_observed.items())
        ],
    )
    partition_manifest_path = (
        output_dir
        / "signalforge_lifecycle_revised_outcome_partition_manifest.csv"
    )
    write_csv(partition_manifest_path, partition_rows)

    transition_path = (
        output_dir
        / "signalforge_lifecycle_revised_outcome_state_transition.csv"
    )
    write_csv(
        transition_path,
        _query_dicts(
            connection,
            """
            SELECT o.data_state AS original_data_state,
                   r.data_state AS revised_data_state,
                   r.outcome_label_source,
                   COUNT(*)::BIGINT AS structure_count
              FROM original_outcomes o
              JOIN revised_outcomes r USING (structure_id)
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    candidate_type_path = (
        output_dir
        / "signalforge_lifecycle_revised_outcome_by_candidate_type.csv"
    )
    write_csv(
        candidate_type_path,
        _query_dicts(
            connection,
            """
            SELECT CASE WHEN is_current_control THEN 'current_control'
                        ELSE 'expanded_alternative' END AS candidate_type,
                   outcome_label_source,
                   data_state,
                   COUNT(*)::BIGINT AS structure_count
              FROM revised_outcomes
             GROUP BY 1,2,3
             ORDER BY 1,2,3
            """,
        ),
    )

    policy_year_path = (
        output_dir
        / "signalforge_lifecycle_revised_prior_close_by_year.csv"
    )
    write_csv(
        policy_year_path,
        _query_dicts(
            connection,
            """
            SELECT decision_year,data_state,
                   COUNT(*)::BIGINT AS structure_count,
                   AVG(CASE WHEN data_state='complete'
                            THEN net_executable_adjusted_return END)
                       AS average_adjusted_return,
                   MEDIAN(CASE WHEN data_state='complete'
                               THEN net_executable_adjusted_return END)
                       AS median_adjusted_return
              FROM revised_outcomes
             WHERE outcome_label_source='prespecified_prior_close'
             GROUP BY 1,2
             ORDER BY 1,2
            """,
        ),
    )

    checkpoint_snapshot_path = (
        output_dir
        / "signalforge_lifecycle_revised_outcome_checkpoint_snapshot.json"
    )
    write_json(checkpoint_snapshot_path, checkpoint)

    success_path = cache_root / "_SUCCESS.json"
    summary_path = (
        output_dir
        / "signalforge_all_structure_lifecycle_revised_outcome_materialization_summary.json"
    )
    summary = {
        "adapter_type": "all_structure_lifecycle_revised_outcome_materialization_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_lifecycle_revised_outcome_materialization",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "original_summary_path": str(inputs["original_summary_path"]),
            "original_summary_sha256": sha256(inputs["original_summary_path"]),
            "original_parquet_glob": inputs["original_parquet_glob"],
            "economic_summary_path": str(inputs["economic_summary_path"]),
            "economic_summary_sha256": sha256(inputs["economic_summary_path"]),
            "selected_policy_outcomes_path": str(
                inputs["selected_policy_outcomes_path"]
            ),
            "selected_policy_outcomes_sha256": sha256(
                inputs["selected_policy_outcomes_path"]
            ),
            "structure_cache_root": str(inputs["structure_cache_root"]),
            "original_source_sha256": sha256(inputs["original_source"]),
            "economic_source_sha256": sha256(inputs["economic_source"]),
        },
        "policy_contract": {
            "base_lifecycle_policy_id":
                "scheduled_close_common_date.planning_25pct_fees.v1",
            "supplemental_lifecycle_policy_id": SELECTED_POLICY_ID,
            "supplemental_maximum_prior_calendar_days": 5,
            "supplemental_maximum_holding_period_shortfall_fraction": 0.20,
            "original_complete_outcomes_preserved_exactly": True,
            "selected_policy_outcomes_merged_exactly": True,
            "remaining_missing_common_date_rows_retained": True,
            "future_profitability_used_to_select_policy": False,
            "policy_promoted_to_canonical": False,
        },
        "metrics": {
            "materialized_row_count": int(revised_counts[0]),
            "unique_structure_id_count": int(revised_counts[1]),
            "materialized_current_control_count": int(revised_counts[2]),
            "complete_outcome_count": int(revised_counts[3]),
            "multi_expiration_contract_only_count": int(revised_counts[4]),
            "missing_common_date_count": int(revised_counts[5]),
            "executable_risk_capital_missing_count": int(revised_counts[6]),
            "execution_price_kind_flip_count": int(revised_counts[7]),
            "prior_close_policy_row_count": int(revised_counts[8]),
            "scheduled_close_row_count": int(revised_counts[9]),
            "new_complete_outcome_count": EXPECTED_SELECTED_COMPLETE,
            "complete_outcome_increase_fraction":
                EXPECTED_SELECTED_COMPLETE / EXPECTED_ORIGINAL_COMPLETE,
            "same_expiration_completion_fraction":
                EXPECTED_REVISED_COMPLETE / EXPECTED_SAME_EXPIRATION,
            "all_structure_complete_fraction":
                EXPECTED_REVISED_COMPLETE / EXPECTED_TOTAL_ROWS,
            "remaining_same_expiration_censored_fraction":
                (
                    EXPECTED_REVISED_MISSING_COMMON_DATE
                    + EXPECTED_REVISED_RISK_MISSING
                    + EXPECTED_REVISED_PRICE_KIND_FLIP
                )
                / EXPECTED_SAME_EXPIRATION,
            "original_nonselected_forward_difference_count":
                original_nonselected_forward,
            "original_nonselected_reverse_difference_count":
                original_nonselected_reverse,
            "selected_forward_difference_count": selected_forward,
            "selected_reverse_difference_count": selected_reverse,
            "original_complete_forward_difference_count":
                original_complete_forward,
            "original_complete_reverse_difference_count":
                original_complete_reverse,
        },
        "state_counts": revised_state_counts_observed,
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
            "parquet_glob": revised_glob,
            "checkpoint_path": str(checkpoint_path(cache_root)),
            "success_path": str(success_path),
        },
        "paths": {
            "summary": str(summary_path),
            "state_counts": str(state_counts_path),
            "partition_manifest": str(partition_manifest_path),
            "state_transition": str(transition_path),
            "candidate_type": str(candidate_type_path),
            "prior_close_by_year": str(policy_year_path),
            "checkpoint_snapshot": str(checkpoint_snapshot_path),
        },
        "assessment": {
            "expectancy_training_authorized": False,
            "label_availability_bias_review_required": True,
            "interpretation": (
                "The shadow materialization now contains all original outcomes plus "
                "the prespecified prior-close recovery labels. Remaining non-complete "
                "same-expiration rows stay explicit rather than being dropped or assigned "
                "zero returns."
            ),
        },
        "recommended_next_action": (
            "audit historical label availability and construct coverage/confidence "
            "features by strategy, horizon, year, symbol, liquidity and candidate type "
            "before authorizing leakage-safe walk-forward expectancy training."
            if not blockers
            else "resolve revised materialization blockers before any expectancy work."
        ),
        "canonical_mutation_policy": "none",
        "outcome_materialization_performed": True,
        "expectancy_trained": False,
        "training_authorized": False,
        "paper_candidate_lock_authorized": False,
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
                    "signalforge_all_structure_lifecycle_revised_outcome_materialization_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": cache_key,
                "completed_utc": utc_stamp(),
                "materialized_row_count": int(revised_counts[0]),
                "complete_outcome_count": int(revised_counts[3]),
                "original_complete_preservation_difference_count":
                    original_complete_forward + original_complete_reverse,
                "selected_policy_merge_difference_count":
                    selected_forward + selected_reverse,
                "summary_path": str(summary_path),
                "canonical_mutation_policy": "none",
                "expectancy_trained": False,
                "promotion_performed": False,
                "commit_performed": False,
            },
        )

    connection.close()

    print("", flush=True)
    print("--- lifecycle-revised outcome materialization compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"materialized_row_count: {int(revised_counts[0]):,}", flush=True)
    print(f"complete_outcome_count: {int(revised_counts[3]):,}", flush=True)
    print(f"new_complete_outcome_count: {EXPECTED_SELECTED_COMPLETE:,}", flush=True)
    print(
        f"same_expiration_completion_fraction: "
        f"{EXPECTED_REVISED_COMPLETE / EXPECTED_SAME_EXPIRATION:.6f}",
        flush=True,
    )
    print(
        f"remaining_missing_common_date_count: {int(revised_counts[5]):,}",
        flush=True,
    )
    print(
        "original_complete_preservation_difference_count: "
        f"{original_complete_forward + original_complete_reverse:,}",
        flush=True,
    )
    print(
        "selected_policy_merge_difference_count: "
        f"{selected_forward + selected_reverse:,}",
        flush=True,
    )
    print("expectancy_training_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
