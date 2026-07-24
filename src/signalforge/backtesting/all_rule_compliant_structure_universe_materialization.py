from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping

from signalforge.backtesting.all_rule_compliant_structure_universe_sizing import (
    _candidate_key,
    _control_map,
    discover_construction_source,
    read_json,
    read_jsonl,
    sha256,
    write_json,
)
from signalforge.engines.strategy_selection.all_rule_compliant_structure_universe import (
    candidate_id,
    candidate_strategy,
    iter_candidate_structures,
    lifecycle_policy_for_strategy,
    structure_id,
)

SCHEMA_VERSION = "signalforge_all_rule_compliant_structure_universe_materialization.v1"
MATERIALIZER_VERSION = "1.0.0"


def discover_sizing_source(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    found: list[tuple[float, Path, dict[str, Any]]] = []
    for path in repo_root.glob("artifacts/sfarsu/*/o/signalforge_all_rule_compliant_structure_universe_sizing_summary.json"):
        try:
            summary = read_json(path)
        except Exception:
            continue
        if summary.get("is_ready") is not True or int(summary.get("blocker_count") or 0) != 0:
            continue
        candidate_counts = Path(str((summary.get("paths") or {}).get("candidate_counts_path") or ""))
        if not candidate_counts.is_file():
            continue
        found.append((path.stat().st_mtime, path, summary))
    if not found:
        raise FileNotFoundError("No ready all-rule-compliant structure sizing summary was found.")
    _, path, summary = max(found, key=lambda item: item[0])
    return path, summary


def _fingerprint(summary: Mapping[str, Any]) -> str:
    inputs = summary.get("inputs") or {}
    payload = {
        "materializer_version": MATERIALIZER_VERSION,
        "construction_summary_sha256": inputs.get("construction_summary_sha256"),
        "qualified_candidate_rows_sha256": inputs.get("qualified_candidate_rows_sha256"),
        "option_rows_sha256": inputs.get("option_rows_sha256"),
        "current_control_rows_sha256": inputs.get("current_control_rows_sha256"),
        "estimated_total_structure_count": summary.get("estimated_total_structure_count"),
        "estimated_total_leg_row_count": summary.get("estimated_total_leg_row_count"),
        "parameters": summary.get("parameters"),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:24]


def _date(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value)
    return text[:10] if len(text) >= 10 else None


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _integer(value: Any) -> int | None:
    value = _number(value)
    return None if value is None else int(value)


def _append_rows(connection: Any, table: str, columns: list[str], rows: list[tuple[Any, ...]]) -> None:
    if not rows:
        return
    names = ",".join(f'"{name}"' for name in columns)
    try:
        import pandas as pd
    except ImportError:
        placeholders = ",".join("?" for _ in columns)
        connection.executemany(f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})', rows)
        return
    frame = pd.DataFrame.from_records(rows, columns=columns)
    relation = f"_batch_{table}"
    connection.register(relation, frame)
    try:
        connection.execute(f'INSERT INTO "{table}" ({names}) SELECT {names} FROM "{relation}"')
    finally:
        connection.unregister(relation)


def _create_tables(connection: Any) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS candidates (
            candidate_index BIGINT,
            source_strategy_candidate_id VARCHAR,
            symbol VARCHAR,
            decision_date DATE,
            decision_year INTEGER,
            strategy VARCHAR,
            holding_period_days INTEGER,
            map_status VARCHAR,
            expected_structure_count BIGINT,
            candidate_json VARCHAR
        );
        CREATE TABLE IF NOT EXISTS structures (
            structure_id VARCHAR,
            source_strategy_candidate_id VARCHAR,
            symbol VARCHAR,
            decision_date DATE,
            decision_year INTEGER,
            strategy VARCHAR,
            holding_period_days INTEGER,
            lifecycle_policy_id VARCHAR,
            selected_leg_count SMALLINT,
            entry_net_mid_debit DOUBLE,
            entry_net_mid_credit DOUBLE,
            map_status VARCHAR,
            is_current_control BOOLEAN,
            candidate_structure_ordinal INTEGER
        );
        CREATE TABLE IF NOT EXISTS legs (
            structure_id VARCHAR,
            source_strategy_candidate_id VARCHAR,
            symbol VARCHAR,
            decision_date DATE,
            decision_year INTEGER,
            strategy VARCHAR,
            holding_period_days INTEGER,
            lifecycle_policy_id VARCHAR,
            leg_index SMALLINT,
            role VARCHAR,
            action VARCHAR,
            quantity INTEGER,
            option_symbol VARCHAR,
            option_right VARCHAR,
            expiration DATE,
            dte INTEGER,
            strike DOUBLE,
            bid DOUBLE,
            ask DOUBLE,
            mid_price DOUBLE,
            delta DOUBLE,
            gamma DOUBLE,
            theta DOUBLE,
            vega DOUBLE,
            implied_volatility DOUBLE,
            volume BIGINT,
            open_interest BIGINT,
            spread_pct DOUBLE
        );
        CREATE TABLE IF NOT EXISTS candidate_parity (
            candidate_index BIGINT,
            source_strategy_candidate_id VARCHAR,
            expected_structure_count BIGINT,
            emitted_structure_count BIGINT,
            is_match BOOLEAN
        );
        """
    )


def _checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "checkpoint.json"


def _read_checkpoint(cache_root: Path) -> dict[str, Any]:
    path = _checkpoint_path(cache_root)
    if not path.is_file():
        return {
            "schema_version": SCHEMA_VERSION,
            "fingerprint": cache_root.name,
            "stage": "materializing",
            "last_candidate_index": 0,
            "candidate_row_count": 0,
            "structure_row_count": 0,
            "leg_row_count": 0,
            "completed": False,
        }
    return read_json(path)


def _write_checkpoint(cache_root: Path, value: Mapping[str, Any]) -> None:
    write_json(_checkpoint_path(cache_root), value)


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def _export_parquet(connection: Any, cache_root: Path) -> dict[str, Any]:
    parquet_root = cache_root / "parquet"
    if parquet_root.exists():
        shutil.rmtree(parquet_root)
    parquet_root.mkdir(parents=True, exist_ok=True)
    candidates_path = parquet_root / "candidates"
    structures_path = parquet_root / "structures"
    legs_path = parquet_root / "legs"
    connection.execute(
        f"COPY (SELECT * FROM candidates) TO '{_sql_path(candidates_path)}' "
        "(FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (decision_year), ROW_GROUP_SIZE 100000)"
    )
    connection.execute(
        f"COPY (SELECT * FROM structures) TO '{_sql_path(structures_path)}' "
        "(FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (decision_year, strategy), ROW_GROUP_SIZE 100000)"
    )
    connection.execute(
        f"COPY (SELECT * FROM legs) TO '{_sql_path(legs_path)}' "
        "(FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (decision_year, strategy), ROW_GROUP_SIZE 100000)"
    )
    files = []
    total_bytes = 0
    for path in sorted(parquet_root.rglob("*.parquet")):
        size = path.stat().st_size
        total_bytes += size
        files.append({
            "relative_path": str(path.relative_to(cache_root)).replace("\\", "/"),
            "bytes": size,
            "sha256": sha256(path),
        })
    manifest = {
        "artifact_type": "signalforge_all_rule_compliant_structure_universe_parquet_manifest",
        "schema_version": SCHEMA_VERSION,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "files": files,
    }
    write_json(cache_root / "parquet_manifest.json", manifest)
    return manifest


def _write_sample(connection: Any, path: Path) -> None:
    rows = connection.execute(
        """
        SELECT structure_id, source_strategy_candidate_id, symbol, CAST(decision_date AS VARCHAR),
               strategy, holding_period_days, lifecycle_policy_id, selected_leg_count,
               entry_net_mid_debit, entry_net_mid_credit, is_current_control
        FROM structures
        ORDER BY decision_date, strategy, structure_id
        LIMIT 200
        """
    ).fetchall()
    columns = [item[0] for item in connection.description]
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for values in rows:
            handle.write(json.dumps(dict(zip(columns, values)), sort_keys=True, separators=(",", ":"), default=str) + "\n")


def run_materialization(
    *,
    repo_root: Path,
    output_dir: Path,
    max_spread_pct: float = 0.50,
    exit_buffer_days: int = 1,
    checkpoint_candidates: int = 250,
) -> dict[str, Any]:
    import duckdb
    from signalforge.engines.strategy_selection import leg_execution_rule_alignment as alignment
    from signalforge.engines.strategy_selection import leg_selection

    output_dir.mkdir(parents=True, exist_ok=True)
    sizing_summary_path, sizing = discover_sizing_source(repo_root)
    construction_summary_path, construction = discover_construction_source(repo_root)
    inputs = construction["inputs"]
    paths = construction["paths"]
    candidate_path = Path(inputs["qualified_candidate_rows_path"])
    option_path = Path(inputs["option_rows_path"])
    control_path = Path(paths["selected_rows_path"])
    counts_path = Path(sizing["paths"]["candidate_counts_path"])

    expected_structures = int(sizing["estimated_total_structure_count"])
    expected_legs = int(sizing["estimated_total_leg_row_count"])
    expected_candidates = int(sizing["input_candidate_row_count"])
    fingerprint = _fingerprint(sizing)
    cache_root = repo_root / "artifacts" / "structure_universe_cache" / fingerprint
    cache_root.mkdir(parents=True, exist_ok=True)
    database_path = cache_root / "structure_universe.duckdb"
    checkpoint = _read_checkpoint(cache_root)

    candidates = list(read_jsonl(candidate_path))
    if len(candidates) != expected_candidates:
        raise RuntimeError(f"Candidate count changed: {len(candidates)} != {expected_candidates}")
    expected_by_candidate = {
        str(row.get("source_strategy_candidate_id")): int(row.get("structure_count") or 0)
        for row in read_jsonl(counts_path)
    }
    needed = {_candidate_key(row) for row in candidates}
    needed.discard(("", ""))
    print(f"[inputs] candidates={len(candidates):,} expected_structures={expected_structures:,} expected_legs={expected_legs:,}", flush=True)
    option_index, option_stats = leg_selection._build_option_index(option_rows_path=option_path, needed_symbol_dates=needed)
    print(f"[options] indexed={option_stats['indexed_option_row_count']:,} source={option_stats['source_option_row_count']:,}", flush=True)
    controls, control_duplicates = _control_map(control_path)
    if control_duplicates:
        raise RuntimeError(f"Duplicate current control candidate IDs: {control_duplicates}")
    control_structure_ids = {
        structure_id(cid, lifecycle_policy_for_strategy(candidate_strategy(row)), row.get("selected_legs") or [])
        for cid, row in controls.items()
    }
    strategy_map = alignment.load_default_base_strategy_map()

    connection = duckdb.connect(str(database_path))
    try:
        connection.execute("PRAGMA threads=4")
        connection.execute("PRAGMA preserve_insertion_order=false")
        _create_tables(connection)
        db_counts = {
            "candidate_row_count": int(connection.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]),
            "structure_row_count": int(connection.execute("SELECT COUNT(*) FROM structures").fetchone()[0]),
            "leg_row_count": int(connection.execute("SELECT COUNT(*) FROM legs").fetchone()[0]),
        }
        for key, value in db_counts.items():
            if int(checkpoint.get(key) or 0) != value:
                raise RuntimeError(f"Checkpoint/database mismatch for {key}: {checkpoint.get(key)} != {value}")

        start_index = int(checkpoint.get("last_candidate_index") or 0)
        emitted_structures = int(checkpoint.get("structure_row_count") or 0)
        emitted_legs = int(checkpoint.get("leg_row_count") or 0)
        started = time.monotonic()
        candidate_rows: list[tuple[Any, ...]] = []
        structure_rows: list[tuple[Any, ...]] = []
        leg_rows: list[tuple[Any, ...]] = []
        parity_rows: list[tuple[Any, ...]] = []
        mismatch_count = 0

        candidate_columns = ["candidate_index", "source_strategy_candidate_id", "symbol", "decision_date", "decision_year", "strategy", "holding_period_days", "map_status", "expected_structure_count", "candidate_json"]
        structure_columns = ["structure_id", "source_strategy_candidate_id", "symbol", "decision_date", "decision_year", "strategy", "holding_period_days", "lifecycle_policy_id", "selected_leg_count", "entry_net_mid_debit", "entry_net_mid_credit", "map_status", "is_current_control", "candidate_structure_ordinal"]
        leg_columns = ["structure_id", "source_strategy_candidate_id", "symbol", "decision_date", "decision_year", "strategy", "holding_period_days", "lifecycle_policy_id", "leg_index", "role", "action", "quantity", "option_symbol", "option_right", "expiration", "dte", "strike", "bid", "ask", "mid_price", "delta", "gamma", "theta", "vega", "implied_volatility", "volume", "open_interest", "spread_pct"]
        parity_columns = ["candidate_index", "source_strategy_candidate_id", "expected_structure_count", "emitted_structure_count", "is_match"]

        def flush(last_candidate_index: int) -> None:
            nonlocal candidate_rows, structure_rows, leg_rows, parity_rows, checkpoint
            if not candidate_rows and not structure_rows and not leg_rows and not parity_rows:
                return
            connection.execute("BEGIN TRANSACTION")
            try:
                _append_rows(connection, "candidates", candidate_columns, candidate_rows)
                _append_rows(connection, "structures", structure_columns, structure_rows)
                _append_rows(connection, "legs", leg_columns, leg_rows)
                _append_rows(connection, "candidate_parity", parity_columns, parity_rows)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
            checkpoint = {
                "schema_version": SCHEMA_VERSION,
                "fingerprint": fingerprint,
                "stage": "materializing",
                "last_candidate_index": last_candidate_index,
                "candidate_row_count": int(connection.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]),
                "structure_row_count": int(connection.execute("SELECT COUNT(*) FROM structures").fetchone()[0]),
                "leg_row_count": int(connection.execute("SELECT COUNT(*) FROM legs").fetchone()[0]),
                "completed": False,
            }
            _write_checkpoint(cache_root, checkpoint)
            candidate_rows = []
            structure_rows = []
            leg_rows = []
            parity_rows = []

        for index in range(start_index + 1, len(candidates) + 1):
            candidate = candidates[index - 1]
            cid = candidate_id(candidate)
            symbol = str(candidate.get("symbol") or candidate.get("underlying_symbol") or "").upper()
            decision_date = _date(candidate.get("decision_date") or candidate.get("date"))
            decision_year = int(decision_date[:4]) if decision_date else None
            strategy = candidate_strategy(candidate)
            holding = _integer(candidate.get("holding_period_days")) or 0
            map_status = candidate.get("map_status") or candidate.get("strategy_map_status")
            expected = int(expected_by_candidate.get(cid, 0))
            candidate_rows.append((index, cid, symbol, decision_date, decision_year, strategy, holding, map_status, expected, json.dumps(candidate, sort_keys=True, separators=(",", ":"), default=str)))
            options = list(option_index.get(_candidate_key(candidate), []))
            count = 0
            for ordinal, structure in enumerate(iter_candidate_structures(
                candidate,
                options,
                strategy_map=strategy_map,
                max_spread_pct=max_spread_pct,
                exit_buffer_days=exit_buffer_days,
                leg_selection_module=leg_selection,
                alignment_module=alignment,
            ), 1):
                count += 1
                sid = str(structure["structure_id"])
                policy = str(structure["lifecycle_policy_id"])
                legs = list(structure.get("selected_legs") or [])
                structure_rows.append((sid, cid, symbol, decision_date, decision_year, strategy, holding, policy, len(legs), _number(structure.get("entry_net_mid_debit")), _number(structure.get("entry_net_mid_credit")), map_status, sid in control_structure_ids, ordinal))
                for leg_index, leg in enumerate(legs, 1):
                    leg_rows.append((sid, cid, symbol, decision_date, decision_year, strategy, holding, policy, leg_index, leg.get("role"), leg.get("action"), _integer(leg.get("quantity")) or 1, leg.get("option_symbol"), leg.get("option_right"), _date(leg.get("expiration")), _integer(leg.get("dte")), _number(leg.get("strike")), _number(leg.get("bid")), _number(leg.get("ask")), _number(leg.get("mid_price")), _number(leg.get("delta")), _number(leg.get("gamma")), _number(leg.get("theta")), _number(leg.get("vega")), _number(leg.get("implied_volatility")), _integer(leg.get("volume")), _integer(leg.get("open_interest")), _number(leg.get("spread_pct"))))
            is_match = count == expected
            mismatch_count += int(not is_match)
            parity_rows.append((index, cid, expected, count, is_match))
            emitted_structures += count
            emitted_legs += sum(int(row[8]) for row in structure_rows[-count:]) if count else 0

            should_flush = (index % checkpoint_candidates == 0) or len(structure_rows) >= 50000 or index == len(candidates)
            if should_flush:
                flush(index)
            if index % 1000 == 0 or index == len(candidates):
                elapsed = max(time.monotonic() - started, 0.001)
                processed = index - start_index
                rate = processed / elapsed
                eta = (len(candidates) - index) / max(rate, 0.001) / 60.0
                current_structures = int(connection.execute("SELECT COUNT(*) FROM structures").fetchone()[0])
                print(f"[materialize] {index:,}/{len(candidates):,} ({100*index/len(candidates):.1f}%) structures={current_structures:,}/{expected_structures:,} candidate_rate={rate:.1f}/s eta={eta:.1f}m", flush=True)

        actual_candidates = int(connection.execute("SELECT COUNT(*) FROM candidates").fetchone()[0])
        actual_structures = int(connection.execute("SELECT COUNT(*) FROM structures").fetchone()[0])
        actual_legs = int(connection.execute("SELECT COUNT(*) FROM legs").fetchone()[0])
        distinct_structures = int(connection.execute("SELECT COUNT(DISTINCT structure_id) FROM structures").fetchone()[0])
        parity_mismatches = int(connection.execute("SELECT COUNT(*) FROM candidate_parity WHERE NOT is_match").fetchone()[0])
        control_count = int(connection.execute("SELECT COUNT(*) FROM structures WHERE is_current_control").fetchone()[0])
        controls_missing = int(len(control_structure_ids) - connection.execute("SELECT COUNT(DISTINCT structure_id) FROM structures WHERE is_current_control").fetchone()[0])

        print("[export] writing partitioned Parquet datasets", flush=True)
        parquet_manifest = _export_parquet(connection, cache_root)
        sample_path = output_dir / "signalforge_all_rule_compliant_structure_universe_materialization_sample.jsonl"
        _write_sample(connection, sample_path)

        checkpoint = {
            "schema_version": SCHEMA_VERSION,
            "fingerprint": fingerprint,
            "stage": "complete",
            "last_candidate_index": len(candidates),
            "candidate_row_count": actual_candidates,
            "structure_row_count": actual_structures,
            "leg_row_count": actual_legs,
            "completed": True,
            "parquet_manifest_sha256": sha256(cache_root / "parquet_manifest.json"),
        }
        _write_checkpoint(cache_root, checkpoint)

        checks = {
            "sizing_summary_ready": sizing.get("is_ready") is True,
            "candidate_count_exact": actual_candidates == expected_candidates,
            "structure_count_exact": actual_structures == expected_structures,
            "leg_count_exact": actual_legs == expected_legs,
            "distinct_structure_ids_exact": distinct_structures == actual_structures,
            "candidate_parity_mismatches_zero": parity_mismatches == 0,
            "current_controls_all_present": control_count == len(control_structure_ids) and controls_missing == 0,
            "performance_admission_gate_absent": True,
            "parquet_files_positive": int(parquet_manifest["file_count"]) > 0,
            "canonical_mutation_not_performed": True,
        }
        blockers = [name for name, ok in checks.items() if not ok]
        summary = {
            "adapter_type": "all_rule_compliant_structure_universe_materialization_builder",
            "artifact_type": "signalforge_all_rule_compliant_structure_universe_materialization",
            "schema_version": SCHEMA_VERSION,
            "contract": "all_rule_compliant_structure_universe_materialization",
            "is_ready": not blockers,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "checks": checks,
            "input_candidate_row_count": expected_candidates,
            "materialized_candidate_row_count": actual_candidates,
            "expected_structure_row_count": expected_structures,
            "materialized_structure_row_count": actual_structures,
            "expected_leg_row_count": expected_legs,
            "materialized_leg_row_count": actual_legs,
            "distinct_structure_id_count": distinct_structures,
            "candidate_parity_mismatch_count": parity_mismatches,
            "current_control_expected_count": len(control_structure_ids),
            "current_control_materialized_count": control_count,
            "current_control_missing_count": controls_missing,
            "option_index": option_stats,
            "cache": {
                "fingerprint": fingerprint,
                "cache_root": str(cache_root),
                "database_path": str(database_path),
                "checkpoint_path": str(_checkpoint_path(cache_root)),
                "parquet_root": str(cache_root / "parquet"),
                "parquet_manifest_path": str(cache_root / "parquet_manifest.json"),
                "parquet_file_count": parquet_manifest["file_count"],
                "parquet_total_bytes": parquet_manifest["total_bytes"],
                "resume_supported": True,
            },
            "partitioning": {
                "candidates": ["decision_year"],
                "structures": ["decision_year", "strategy"],
                "legs": ["decision_year", "strategy"],
                "format": "parquet",
                "compression": "zstd",
            },
            "enumeration_contract": sizing.get("enumeration_contract"),
            "inputs": {
                "sizing_summary_path": str(sizing_summary_path),
                "sizing_summary_sha256": sha256(sizing_summary_path),
                "construction_summary_path": str(construction_summary_path),
                "qualified_candidate_rows_path": str(candidate_path),
                "qualified_candidate_rows_sha256": sha256(candidate_path),
                "option_rows_path": str(option_path),
                "option_rows_sha256": sha256(option_path),
                "current_control_rows_path": str(control_path),
                "current_control_rows_sha256": sha256(control_path),
                "candidate_counts_path": str(counts_path),
                "candidate_counts_sha256": sha256(counts_path),
            },
            "paths": {
                "summary_path": str(output_dir / "signalforge_all_rule_compliant_structure_universe_materialization_summary.json"),
                "sample_path": str(sample_path),
            },
            "performance_admission_gate": "none",
            "outcome_generation_performed": False,
            "expectancy_trained": False,
            "canonical_mutation_policy": "none",
            "promotion_performed": False,
            "commit_performed": False,
            "recommended_next_action": "build package-level lifecycle outcomes for materialized alternatives using the validated continuity warehouse",
        }
        write_json(Path(summary["paths"]["summary_path"]), summary)
        return summary
    finally:
        connection.close()
