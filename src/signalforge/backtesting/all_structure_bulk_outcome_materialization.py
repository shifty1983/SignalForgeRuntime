from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from signalforge.backtesting import all_structure_bulk_outcome_parity_preflight as preflight

SCHEMA_VERSION = "signalforge_all_structure_bulk_outcome_materialization.v1"
ARTIFACT_TYPE = "signalforge_all_structure_bulk_outcome_materialization"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_bulk_outcome_cache"
EXPECTED_SAME_EXPIRATION = 4_935_443
EXPECTED_MULTI_EXPIRATION = 1_087_756
EXPECTED_BASELINE_ROWS = 63_094
EXPECTED_BASELINE_COMPLETE = 48_494
EXPECTED_BASELINE_MISSING_COMMON_DATE = 14_600
EXPECTED_PREFLIGHT_SOURCE_SHA256 = "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def write_json_atomic(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def write_csv(path: Path, rows: list[Mapping[str, Any]]) -> None:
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


def discover_ready_preflight_summary(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_all_structure_bulk_outcome_parity_preflight_summary.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = preflight.read_json(path)
        except Exception:
            continue
        checks = summary.get("checks") or {}
        source_counts = summary.get("source_counts") or {}
        baseline = summary.get("baseline") or {}
        if (
            summary.get("is_ready") is True
            and int(summary.get("blocker_count") or 0) == 0
            and checks.get("bulk_control_parity_exact") is True
            and int(source_counts.get("structure_row_count") or 0) == preflight.EXPECTED_STRUCTURES
            and int(source_counts.get("leg_row_count") or 0) == preflight.EXPECTED_LEGS
            and int(source_counts.get("current_control_count") or 0) == preflight.EXPECTED_CONTROLS
            and int(source_counts.get("same_expiration_structure_count") or 0) == EXPECTED_SAME_EXPIRATION
            and int(source_counts.get("multi_expiration_contract_only_count") or 0) == EXPECTED_MULTI_EXPIRATION
            and int(baseline.get("row_count") or 0) == EXPECTED_BASELINE_ROWS
            and int(baseline.get("mismatch_count") or 0) == 0
        ):
            return path, summary
    raise FileNotFoundError("No ready exact-parity all-structure bulk outcome preflight was found.")


def installed_preflight_source_path(repo_root: Path) -> Path:
    return repo_root / "src" / "signalforge" / "backtesting" / "all_structure_bulk_outcome_parity_preflight.py"


def validate_input_contract(repo_root: Path) -> dict[str, Any]:
    preflight_path, preflight_summary = discover_ready_preflight_summary(repo_root)
    structure_summary_path, structure_summary = preflight.discover_structure_summary(repo_root)
    continuity_summary_path, continuity_summary = preflight.discover_continuity_summary(repo_root)
    rebuild_summary_path, rebuild_summary = preflight.discover_clean_rebuild_summary(repo_root)

    structure_cache = Path(preflight.clean((structure_summary.get("cache") or {}).get("cache_root")))
    quotes_path = Path(preflight.clean((continuity_summary.get("paths") or {}).get("quotes_valid")))
    baseline_path = Path(preflight.clean((rebuild_summary.get("paths") or {}).get("scheduled_rows_path")))
    source_path = installed_preflight_source_path(repo_root)

    if not source_path.is_file():
        raise FileNotFoundError(f"Installed parity engine source is missing: {source_path}")
    source_hash = preflight.sha256(source_path)
    if source_hash != EXPECTED_PREFLIGHT_SOURCE_SHA256:
        raise ValueError(
            "Installed parity engine source does not match the exact v1.0.2a engine used by the ready preflight. "
            f"Expected {EXPECTED_PREFLIGHT_SOURCE_SHA256}, found {source_hash}."
        )

    expected_inputs = preflight_summary.get("inputs") or {}
    actual = {
        "structure_summary_path": str(structure_summary_path.resolve()),
        "structure_summary_sha256": preflight.sha256(structure_summary_path),
        "structure_cache_root": str(structure_cache.resolve()),
        "continuity_summary_path": str(continuity_summary_path.resolve()),
        "continuity_summary_sha256": preflight.sha256(continuity_summary_path),
        "quotes_valid_path": str(quotes_path.resolve()),
        "quotes_valid_sha256": preflight.sha256(quotes_path),
        "clean_rebuild_summary_path": str(rebuild_summary_path.resolve()),
        "clean_rebuild_summary_sha256": preflight.sha256(rebuild_summary_path),
        "clean_scheduled_rows_path": str(baseline_path.resolve()),
        "clean_scheduled_rows_sha256": preflight.sha256(baseline_path),
    }
    keys_to_match = (
        "structure_summary_sha256",
        "structure_cache_root",
        "continuity_summary_sha256",
        "quotes_valid_sha256",
        "clean_rebuild_summary_sha256",
        "clean_scheduled_rows_sha256",
    )
    mismatches = {
        key: {"expected": preflight.clean(expected_inputs.get(key)), "actual": preflight.clean(actual.get(key))}
        for key in keys_to_match
        if preflight.clean(expected_inputs.get(key)) != preflight.clean(actual.get(key))
    }
    if mismatches:
        raise ValueError(
            "The current universe, quote cache, or clean baseline no longer matches the ready parity preflight. "
            f"Rerun the preflight before materialization. Mismatches: {mismatches}"
        )

    return {
        "preflight_summary_path": str(preflight_path.resolve()),
        "preflight_summary_sha256": preflight.sha256(preflight_path),
        "preflight_engine_source_path": str(source_path.resolve()),
        "preflight_engine_source_sha256": source_hash,
        **actual,
    }


def cache_key_payload(input_contract: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "policy_id": preflight.POLICY_ID,
        "preflight_summary_sha256": input_contract["preflight_summary_sha256"],
        "preflight_engine_source_sha256": input_contract["preflight_engine_source_sha256"],
        "structure_summary_sha256": input_contract["structure_summary_sha256"],
        "quotes_valid_sha256": input_contract["quotes_valid_sha256"],
        "clean_scheduled_rows_sha256": input_contract["clean_scheduled_rows_sha256"],
    }


def build_cache_key(input_contract: Mapping[str, Any]) -> str:
    payload = canonical_json(cache_key_payload(input_contract)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def partition_path(cache_root: Path, decision_year: int) -> Path:
    if decision_year < 1900 or decision_year > 2200:
        raise ValueError(f"Invalid decision year: {decision_year}")
    return cache_root / "parquet" / "outcomes" / f"decision_year={decision_year}" / "part-00000.parquet"


def checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "signalforge_all_structure_bulk_outcome_checkpoint.json"


def load_or_initialize_checkpoint(
    *, cache_root: Path, cache_key: str, input_contract: Mapping[str, Any], policy_contract: Mapping[str, Any]
) -> dict[str, Any]:
    path = checkpoint_path(cache_root)
    if path.is_file():
        value = preflight.read_json(path)
        if value.get("cache_key") != cache_key or value.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"Existing checkpoint contract does not match cache key {cache_key}: {path}")
        if not isinstance(value.get("partitions"), dict):
            raise ValueError(f"Checkpoint partitions payload is invalid: {path}")
        return value
    checkpoint = {
        "artifact_type": CACHE_ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "cache_key": cache_key,
        "created_utc": utc_stamp(),
        "updated_utc": utc_stamp(),
        "input_contract": dict(input_contract),
        "policy_contract": dict(policy_contract),
        "partitions": {},
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json_atomic(path, checkpoint)
    return checkpoint


def partition_entry_is_valid(cache_root: Path, entry: Mapping[str, Any], expected_row_count: int) -> bool:
    if entry.get("state") != "complete":
        return False
    relative = preflight.clean(entry.get("relative_path"))
    if not relative:
        return False
    file_path = cache_root / Path(relative)
    if not file_path.is_file():
        return False
    if int(entry.get("row_count") or -1) != int(expected_row_count):
        return False
    if int(entry.get("bytes") or -1) != file_path.stat().st_size:
        return False
    expected_hash = preflight.clean(entry.get("sha256"))
    return bool(expected_hash and expected_hash == preflight.sha256(file_path))


def scope_table_names(prefix: str) -> list[str]:
    return [
        f"{prefix}_planning_outcomes",
        f"{prefix}_selected_leg_quotes",
        f"{prefix}_selected_exit",
        f"{prefix}_leg_quotes",
        f"{prefix}_base",
        f"{prefix}_legs",
        f"{prefix}_structures",
    ]


def open_source_connection(*, structure_cache: Path, quotes_path: Path, threads: int) -> Any:
    import duckdb

    connection = duckdb.connect(":memory:")
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA threads={max(1, int(threads))}")
    preflight.create_source_views(connection, structure_cache=structure_cache, quotes_path=quotes_path)
    return connection


def source_year_counts(*, structure_cache: Path, quotes_path: Path, threads: int) -> dict[int, int]:
    connection = open_source_connection(structure_cache=structure_cache, quotes_path=quotes_path, threads=threads)
    try:
        null_year_count = int(connection.execute("SELECT COUNT(*) FROM structures_all WHERE decision_year IS NULL").fetchone()[0])
        if null_year_count:
            raise ValueError(f"The structure universe contains {null_year_count} rows with a null decision_year.")
        rows = connection.execute(
            "SELECT CAST(decision_year AS INTEGER), COUNT(*)::BIGINT FROM structures_all GROUP BY 1 ORDER BY 1"
        ).fetchall()
        result = {int(year): int(count) for year, count in rows}
        if sum(result.values()) != preflight.EXPECTED_STRUCTURES:
            raise ValueError(f"Partition source counts do not sum to {preflight.EXPECTED_STRUCTURES}: {result}")
        return result
    finally:
        connection.close()


def materialize_year_partition(
    *,
    structure_cache: Path,
    quotes_path: Path,
    cache_root: Path,
    decision_year: int,
    expected_row_count: int,
    threads: int,
) -> dict[str, Any]:
    destination = partition_path(cache_root, decision_year)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name("part-00000.tmp.parquet")
    if temporary.exists():
        temporary.unlink()

    connection = open_source_connection(structure_cache=structure_cache, quotes_path=quotes_path, threads=threads)
    started = time.monotonic()
    prefix = "year_scope"
    try:
        preflight.build_scope_tables(
            connection,
            prefix=prefix,
            structure_filter_sql=f"CAST(decision_year AS INTEGER)={int(decision_year)}",
        )
        row_count = int(connection.execute(f"SELECT COUNT(*) FROM {prefix}_planning_outcomes").fetchone()[0])
        if row_count != expected_row_count:
            raise ValueError(
                f"Decision year {decision_year} materialized {row_count} rows; expected {expected_row_count}."
            )
        state_rows = connection.execute(
            f"SELECT data_state, COUNT(*)::BIGINT FROM {prefix}_planning_outcomes GROUP BY 1 ORDER BY 1"
        ).fetchall()
        current_control_count = int(
            connection.execute(f"SELECT COUNT(*) FROM {prefix}_planning_outcomes WHERE is_current_control").fetchone()[0]
        )
        complete_count = int(
            connection.execute(f"SELECT COUNT(*) FROM {prefix}_planning_outcomes WHERE data_state='complete'").fetchone()[0]
        )
        connection.execute(
            f"COPY (SELECT * EXCLUDE(decision_year) FROM {prefix}_planning_outcomes ORDER BY structure_id) "
            f"TO {preflight.sql_literal(temporary)} "
            "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)"
        )
    finally:
        for table_name in scope_table_names(prefix):
            connection.execute(f"DROP TABLE IF EXISTS {table_name}")
        connection.close()

    os.replace(temporary, destination)
    runtime_seconds = time.monotonic() - started
    return {
        "state": "complete",
        "decision_year": decision_year,
        "relative_path": str(destination.relative_to(cache_root)),
        "row_count": expected_row_count,
        "complete_count": complete_count,
        "current_control_count": current_control_count,
        "state_counts": {preflight.clean(state): int(count) for state, count in state_rows},
        "bytes": destination.stat().st_size,
        "sha256": preflight.sha256(destination),
        "runtime_seconds": runtime_seconds,
        "completed_utc": utc_stamp(),
    }


def materialized_glob(cache_root: Path) -> str:
    return str((cache_root / "parquet" / "outcomes" / "decision_year=*" / "*.parquet").resolve()).replace("\\", "/")


def _metric_int(metrics: Mapping[str, Any], key: str, default: int = -1) -> int:
    value = metrics.get(key, default)
    return default if value is None else int(value)


def build_readiness_checks(metrics: Mapping[str, Any]) -> dict[str, bool]:
    return {
        "source_structures_exact": _metric_int(metrics, "source_structure_row_count", 0) == preflight.EXPECTED_STRUCTURES,
        "source_legs_exact": _metric_int(metrics, "source_leg_row_count", 0) == preflight.EXPECTED_LEGS,
        "source_controls_exact": _metric_int(metrics, "source_current_control_count", 0) == preflight.EXPECTED_CONTROLS,
        "materialized_rows_exact": _metric_int(metrics, "materialized_row_count", 0) == preflight.EXPECTED_STRUCTURES,
        "materialized_ids_unique": _metric_int(metrics, "unique_structure_id_count", 0) == preflight.EXPECTED_STRUCTURES,
        "source_ids_missing_zero": _metric_int(metrics, "missing_source_structure_id_count") == 0,
        "materialized_ids_excess_zero": _metric_int(metrics, "excess_materialized_structure_id_count") == 0,
        "materialized_controls_exact": _metric_int(metrics, "materialized_current_control_count", 0) == preflight.EXPECTED_CONTROLS,
        "same_expiration_exact": _metric_int(metrics, "same_expiration_structure_count", 0) == EXPECTED_SAME_EXPIRATION,
        "multi_expiration_exact": _metric_int(metrics, "multi_expiration_contract_only_count", 0) == EXPECTED_MULTI_EXPIRATION,
        "complete_outcomes_positive": _metric_int(metrics, "complete_outcome_count", 0) > 0,
        "complete_economics_valid": _metric_int(metrics, "complete_invalid_economics_count") == 0,
        "complete_selected_date_not_before_target": _metric_int(metrics, "complete_selected_before_target_count") == 0,
        "complete_selected_date_not_after_expiration": _metric_int(metrics, "complete_selected_after_expiration_count") == 0,
        "baseline_rows_exact": _metric_int(metrics, "baseline_row_count", 0) == EXPECTED_BASELINE_ROWS,
        "baseline_complete_exact": _metric_int(metrics, "baseline_complete_count", 0) == EXPECTED_BASELINE_COMPLETE,
        "baseline_missing_common_date_exact": _metric_int(metrics, "baseline_missing_common_date_count", 0) == EXPECTED_BASELINE_MISSING_COMMON_DATE,
        "baseline_overlap_exact": _metric_int(metrics, "baseline_overlap_count", 0) == EXPECTED_BASELINE_ROWS,
        "materialized_control_parity_exact": _metric_int(metrics, "control_mismatch_count") == 0,
        "partition_rows_exact": metrics.get("partition_rows_exact") is True,
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
    }


def validate_materialization(
    *,
    repo_root: Path,
    cache_root: Path,
    output_dir: Path,
    input_contract: Mapping[str, Any],
    expected_year_counts: Mapping[int, int],
    threads: int,
) -> tuple[dict[str, Any], dict[str, int], list[dict[str, Any]]]:
    structure_cache = Path(str(input_contract["structure_cache_root"]))
    quotes_path = Path(str(input_contract["quotes_valid_path"]))
    baseline_path = Path(str(input_contract["clean_scheduled_rows_path"]))
    connection = open_source_connection(structure_cache=structure_cache, quotes_path=quotes_path, threads=threads)
    try:
        glob = materialized_glob(cache_root)
        connection.execute(
            f"CREATE VIEW materialized_planning_outcomes AS "
            f"SELECT * FROM read_parquet({preflight.sql_literal(glob)}, hive_partitioning=true)"
        )
        source_counts = connection.execute(
            "SELECT (SELECT COUNT(*) FROM structures_all)::BIGINT, "
            "       (SELECT COUNT(*) FROM legs_all)::BIGINT, "
            "       (SELECT COUNT(*) FROM structures_all WHERE is_current_control)::BIGINT"
        ).fetchone()
        materialized = connection.execute(
            "SELECT COUNT(*)::BIGINT, COUNT(DISTINCT structure_id)::BIGINT, "
            "       SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT, "
            f"       SUM(CASE WHEN lifecycle_policy_id={preflight.sql_literal(preflight.POLICY_ID)} THEN 1 ELSE 0 END)::BIGINT, "
            "       SUM(CASE WHEN data_state='multi_expiration_contract_only' THEN 1 ELSE 0 END)::BIGINT, "
            "       SUM(CASE WHEN data_state='complete' THEN 1 ELSE 0 END)::BIGINT "
            "FROM materialized_planning_outcomes"
        ).fetchone()
        missing_source_ids = int(
            connection.execute(
                "SELECT COUNT(*) FROM structures_all s LEFT JOIN materialized_planning_outcomes m USING (structure_id) "
                "WHERE m.structure_id IS NULL"
            ).fetchone()[0]
        )
        excess_materialized_ids = int(
            connection.execute(
                "SELECT COUNT(*) FROM materialized_planning_outcomes m LEFT JOIN structures_all s USING (structure_id) "
                "WHERE s.structure_id IS NULL"
            ).fetchone()[0]
        )
        complete_invalid = int(
            connection.execute(
                "SELECT COUNT(*) FROM materialized_planning_outcomes WHERE data_state='complete' AND ("
                "selected_exit_date IS NULL OR entry_net_executable_debit IS NULL OR "
                "exit_strategy_executable_value IS NULL OR round_trip_fees_per_contract_dollars IS NULL OR "
                "net_pnl_per_contract_dollars IS NULL OR executable_risk_capital_per_contract_dollars IS NULL OR "
                "executable_risk_capital_per_contract_dollars<=0 OR net_executable_adjusted_return IS NULL OR "
                "NOT isfinite(net_pnl_per_contract_dollars) OR NOT isfinite(executable_risk_capital_per_contract_dollars) OR "
                "NOT isfinite(net_executable_adjusted_return))"
            ).fetchone()[0]
        )
        complete_before_target = int(
            connection.execute(
                "SELECT COUNT(*) FROM materialized_planning_outcomes "
                "WHERE data_state='complete' AND selected_exit_date<target_exit_date"
            ).fetchone()[0]
        )
        complete_after_expiration = int(
            connection.execute(
                "SELECT COUNT(*) FROM materialized_planning_outcomes "
                "WHERE data_state='complete' AND selected_exit_date>earliest_expiration"
            ).fetchone()[0]
        )
        state_rows = connection.execute(
            "SELECT data_state, COUNT(*)::BIGINT FROM materialized_planning_outcomes GROUP BY 1 ORDER BY 1"
        ).fetchall()
        year_rows = connection.execute(
            "SELECT CAST(decision_year AS INTEGER), COUNT(*)::BIGINT FROM materialized_planning_outcomes GROUP BY 1 ORDER BY 1"
        ).fetchall()
        observed_year_counts = {int(year): int(count) for year, count in year_rows}
        partition_rows_exact = observed_year_counts == {int(year): int(count) for year, count in expected_year_counts.items()}

        baseline_stats = preflight.load_baseline(connection, baseline_path)
        connection.execute(
            "CREATE VIEW control_planning_outcomes AS "
            "SELECT * FROM materialized_planning_outcomes WHERE is_current_control"
        )
        connection.execute(f"CREATE TABLE materialized_control_mismatches AS {preflight.mismatch_sql('control')}")
        mismatch_reason_rows = connection.execute(
            "SELECT mismatch_reason, COUNT(*)::BIGINT FROM materialized_control_mismatches "
            "WHERE mismatch_reason IS NOT NULL GROUP BY 1 ORDER BY 1"
        ).fetchall()
        mismatch_reason_counts = {preflight.clean(reason): int(count) for reason, count in mismatch_reason_rows}
        mismatch_count = sum(mismatch_reason_counts.values())
        baseline_overlap = int(
            connection.execute(
                "SELECT COUNT(*) FROM materialized_control_mismatches WHERE structure_id IS NOT NULL"
            ).fetchone()[0]
        )
        mismatch_query = connection.execute(
            "SELECT * FROM materialized_control_mismatches WHERE mismatch_reason IS NOT NULL "
            "ORDER BY mismatch_reason, source_strategy_candidate_id LIMIT 500"
        )
        mismatch_columns = [description[0] for description in mismatch_query.description]
        mismatch_rows = [dict(zip(mismatch_columns, row)) for row in mismatch_query.fetchall()]

        state_counts = {preflight.clean(state): int(count) for state, count in state_rows}
        metrics = {
            "source_structure_row_count": int(source_counts[0]),
            "source_leg_row_count": int(source_counts[1]),
            "source_current_control_count": int(source_counts[2]),
            "materialized_row_count": int(materialized[0]),
            "unique_structure_id_count": int(materialized[1]),
            "materialized_current_control_count": int(materialized[2]),
            "same_expiration_structure_count": int(materialized[3]),
            "multi_expiration_contract_only_count": int(materialized[4]),
            "complete_outcome_count": int(materialized[5]),
            "missing_source_structure_id_count": missing_source_ids,
            "excess_materialized_structure_id_count": excess_materialized_ids,
            "complete_invalid_economics_count": complete_invalid,
            "complete_selected_before_target_count": complete_before_target,
            "complete_selected_after_expiration_count": complete_after_expiration,
            "baseline_row_count": int(baseline_stats["row_count"]),
            "baseline_complete_count": int(baseline_stats["state_counts"].get("complete", 0)),
            "baseline_missing_common_date_count": int(
                baseline_stats["state_counts"].get("partial_missing_target_through_forward_common_date", 0)
            ),
            "baseline_overlap_count": baseline_overlap,
            "control_mismatch_count": mismatch_count,
            "control_mismatch_reason_counts": mismatch_reason_counts,
            "partition_rows_exact": partition_rows_exact,
            "observed_year_counts": observed_year_counts,
        }
        return metrics, state_counts, mismatch_rows
    finally:
        connection.close()


def run_materialization(*, repo_root: Path, output_dir: Path, threads: int = 4) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()

    input_contract = validate_input_contract(repo_root)
    preflight_summary = preflight.read_json(Path(str(input_contract["preflight_summary_path"])))
    policy_contract = dict(preflight_summary.get("policy_contract") or {})
    cache_key = build_cache_key(input_contract)
    cache_root = repo_root / "artifacts" / "all_structure_outcome_cache" / cache_key
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint = load_or_initialize_checkpoint(
        cache_root=cache_root,
        cache_key=cache_key,
        input_contract=input_contract,
        policy_contract=policy_contract,
    )

    structure_cache = Path(str(input_contract["structure_cache_root"]))
    quotes_path = Path(str(input_contract["quotes_valid_path"]))
    year_counts = source_year_counts(structure_cache=structure_cache, quotes_path=quotes_path, threads=threads)
    resumed_partition_count = 0
    built_partition_count = 0
    partition_rows: list[dict[str, Any]] = []

    print(
        f"[materialize] cache={cache_key} partitions={len(year_counts)} structures={sum(year_counts.values()):,}",
        flush=True,
    )
    for index, (decision_year, expected_count) in enumerate(year_counts.items(), start=1):
        key = str(decision_year)
        existing = (checkpoint.get("partitions") or {}).get(key)
        if isinstance(existing, Mapping) and partition_entry_is_valid(cache_root, existing, expected_count):
            resumed_partition_count += 1
            entry = dict(existing)
            print(
                f"[partition {index}/{len(year_counts)}] decision_year={decision_year} resume rows={expected_count:,}",
                flush=True,
            )
        else:
            print(
                f"[partition {index}/{len(year_counts)}] decision_year={decision_year} build rows={expected_count:,}",
                flush=True,
            )
            entry = materialize_year_partition(
                structure_cache=structure_cache,
                quotes_path=quotes_path,
                cache_root=cache_root,
                decision_year=decision_year,
                expected_row_count=expected_count,
                threads=threads,
            )
            built_partition_count += 1
            checkpoint.setdefault("partitions", {})[key] = entry
            checkpoint["updated_utc"] = utc_stamp()
            write_json_atomic(checkpoint_path(cache_root), checkpoint)
            print(
                f"[partition {index}/{len(year_counts)}] decision_year={decision_year} complete "
                f"rows={entry['row_count']:,} complete_outcomes={entry['complete_count']:,} "
                f"seconds={entry['runtime_seconds']:.3f}",
                flush=True,
            )
        partition_rows.append(entry)

    print("[validate] reconciling all materialized partitions and exact control parity", flush=True)
    metrics, state_counts, mismatch_rows = validate_materialization(
        repo_root=repo_root,
        cache_root=cache_root,
        output_dir=output_dir,
        input_contract=input_contract,
        expected_year_counts=year_counts,
        threads=threads,
    )
    checks = build_readiness_checks(metrics)
    blockers = [name for name, passed in checks.items() if not passed]

    state_counts_path = output_dir / "signalforge_all_structure_bulk_outcome_state_counts.csv"
    write_csv(
        state_counts_path,
        [{"data_state": state, "row_count": count} for state, count in sorted(state_counts.items())],
    )
    partition_manifest_path = output_dir / "signalforge_all_structure_bulk_outcome_partition_manifest.csv"
    write_csv(
        partition_manifest_path,
        [
            {
                "decision_year": row.get("decision_year"),
                "state": row.get("state"),
                "row_count": row.get("row_count"),
                "complete_count": row.get("complete_count"),
                "current_control_count": row.get("current_control_count"),
                "bytes": row.get("bytes"),
                "sha256": row.get("sha256"),
                "runtime_seconds": row.get("runtime_seconds"),
                "relative_path": row.get("relative_path"),
            }
            for row in sorted(partition_rows, key=lambda value: int(value["decision_year"]))
        ],
    )
    mismatch_path = output_dir / "signalforge_all_structure_bulk_outcome_materialized_control_mismatches.csv"
    write_csv(mismatch_path, mismatch_rows)
    checkpoint_snapshot_path = output_dir / "signalforge_all_structure_bulk_outcome_checkpoint_snapshot.json"
    write_json_atomic(checkpoint_snapshot_path, checkpoint)

    success_path = cache_root / "_SUCCESS.json"
    summary_path = output_dir / "signalforge_all_structure_bulk_outcome_materialization_summary.json"
    summary = {
        "adapter_type": "all_structure_bulk_outcome_materialization_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "metrics": metrics,
        "state_counts": state_counts,
        "partitioning": {
            "partition_key": "decision_year",
            "partition_count": len(year_counts),
            "expected_year_counts": year_counts,
            "resumed_partition_count": resumed_partition_count,
            "built_partition_count": built_partition_count,
            "checkpoint_resume_supported": True,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "parquet_glob": materialized_glob(cache_root),
            "checkpoint_path": str(checkpoint_path(cache_root)),
            "success_path": str(success_path),
        },
        "inputs": dict(input_contract),
        "paths": {
            "summary_path": str(summary_path),
            "state_counts_path": str(state_counts_path),
            "partition_manifest_path": str(partition_manifest_path),
            "control_mismatches_path": str(mismatch_path),
            "checkpoint_snapshot_path": str(checkpoint_snapshot_path),
        },
        "policy_contract": policy_contract,
        "runtime_seconds": time.monotonic() - started,
        "canonical_mutation_policy": "none",
        "outcome_materialization_performed": True,
        "expectancy_trained": False,
        "positive_or_negative_expectancy_filter_applied": False,
        "promotion_performed": False,
        "commit_performed": False,
        "recommended_next_action": (
            "build leakage-safe historical expectancy features from complete materialized outcomes, retain the full rule-compliant "
            "candidate universe, and use historical expectancy/probability only to rank each current-period candidate"
            if not blockers
            else "resolve materialization reconciliation blockers before building historical expectancy features"
        ),
    }
    preflight.write_json(summary_path, summary)
    if not blockers:
        write_json_atomic(
            success_path,
            {
                "artifact_type": "signalforge_all_structure_bulk_outcome_materialization_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": cache_key,
                "completed_utc": utc_stamp(),
                "materialized_row_count": metrics["materialized_row_count"],
                "unique_structure_id_count": metrics["unique_structure_id_count"],
                "complete_outcome_count": metrics["complete_outcome_count"],
                "control_mismatch_count": metrics["control_mismatch_count"],
                "summary_path": str(summary_path),
                "canonical_mutation_policy": "none",
                "expectancy_trained": False,
                "promotion_performed": False,
                "commit_performed": False,
            },
        )
    return summary
