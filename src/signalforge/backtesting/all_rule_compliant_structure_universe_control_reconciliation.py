from __future__ import annotations

import hashlib
import json
import math
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = "signalforge_all_rule_compliant_structure_universe_control_reconciliation.v1"
EXPECTED_CONTROLS = 77_470
EXPECTED_CANDIDATES = 162_919
EXPECTED_STRUCTURES = 6_023_199
EXPECTED_LEGS = 17_596_253


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield json.loads(line)


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _action(value: Any, role: Any = None) -> str:
    text = str(value or "").strip().lower().replace("_", " ")
    if text in {"buy", "bto", "buy to open", "long", "debit"}:
        return "buy"
    if text in {"sell", "sto", "sell to open", "short", "credit"}:
        return "sell"
    role_text = str(role or "").strip().lower().replace("_", " ")
    if "short" in role_text or role_text.startswith("sell"):
        return "sell"
    if "long" in role_text or role_text.startswith("buy"):
        return "buy"
    return text


def _quantity(value: Any) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        number = 1
    return abs(number) or 1


def _option_symbol(leg: Mapping[str, Any]) -> str:
    return str(
        leg.get("option_symbol")
        or leg.get("contract_symbol")
        or leg.get("occ_symbol")
        or leg.get("symbol")
        or ""
    ).strip().upper().replace(" ", "")


def _date(value: Any) -> str:
    if value in (None, ""):
        return ""
    text = str(value)
    return text[:10] if len(text) >= 10 else text


def _strike(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(number):
        return ""
    return (f"{number:.8f}").rstrip("0").rstrip(".")


def economic_leg_token(leg: Mapping[str, Any]) -> str:
    symbol = _option_symbol(leg)
    action = _action(leg.get("action") or leg.get("side"), leg.get("role") or leg.get("leg_role"))
    quantity = _quantity(leg.get("quantity") or leg.get("ratio") or leg.get("contracts"))
    if symbol:
        identity = symbol
    else:
        right = str(leg.get("option_right") or leg.get("right") or "").strip().lower()
        identity = ":".join((right, _date(leg.get("expiration")), _strike(leg.get("strike"))))
    return f"{action}:{quantity}:{identity}"


def economic_structure_signature(legs: Iterable[Mapping[str, Any]]) -> str:
    return "|".join(sorted(economic_leg_token(leg) for leg in legs))


def _candidate_id(row: Mapping[str, Any]) -> str:
    return str(
        row.get("source_strategy_candidate_id")
        or row.get("strategy_candidate_id")
        or row.get("candidate_row_id")
        or ""
    )


def _control_rows(path: Path) -> tuple[list[tuple[str, str, int]], int]:
    rows: list[tuple[str, str, int]] = []
    seen: set[str] = set()
    duplicates = 0
    for row in read_jsonl(path):
        cid = _candidate_id(row)
        if not cid:
            continue
        if cid in seen:
            duplicates += 1
        seen.add(cid)
        legs = list(row.get("selected_legs") or row.get("legs") or [])
        rows.append((cid, economic_structure_signature(legs), len(legs)))
    return rows, duplicates


def discover_materialization(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    found: list[tuple[float, Path, dict[str, Any]]] = []
    for path in repo_root.glob(
        "artifacts/sfarsum/*/o/signalforge_all_rule_compliant_structure_universe_materialization_summary.json"
    ):
        try:
            summary = read_json(path)
        except Exception:
            continue
        cache = summary.get("cache") or {}
        database = Path(str(cache.get("database_path") or ""))
        checkpoint = Path(str(cache.get("checkpoint_path") or ""))
        if not database.is_file() or not checkpoint.is_file():
            continue
        if int(summary.get("materialized_structure_row_count") or 0) != EXPECTED_STRUCTURES:
            continue
        if int(summary.get("materialized_leg_row_count") or 0) != EXPECTED_LEGS:
            continue
        found.append((path.stat().st_mtime, path, summary))
    if not found:
        raise FileNotFoundError("No completed six-million-row structure-universe cache was found.")
    _, path, summary = max(found, key=lambda item: item[0])
    return path, summary


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def _refresh_parquet_manifest(cache_root: Path) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    total = 0
    for path in sorted((cache_root / "parquet").rglob("*.parquet")):
        size = path.stat().st_size
        total += size
        files.append(
            {
                "relative_path": str(path.relative_to(cache_root)).replace("\\", "/"),
                "bytes": size,
                "sha256": sha256(path),
            }
        )
    manifest = {
        "artifact_type": "signalforge_all_rule_compliant_structure_universe_parquet_manifest",
        "schema_version": "signalforge_all_rule_compliant_structure_universe_materialization.v1",
        "file_count": len(files),
        "total_bytes": total,
        "files": files,
        "control_reconciliation": {
            "schema_version": SCHEMA_VERSION,
            "signature": "order_independent_candidate_plus_action_quantity_option_symbol",
            "expected_control_count": EXPECTED_CONTROLS,
        },
    }
    write_json(cache_root / "parquet_manifest.json", manifest)
    return manifest


def _remove_tree_with_retries(path: Path, *, attempts: int = 12, delay_seconds: float = 0.5) -> None:
    if not path.exists():
        return
    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except (PermissionError, OSError) as exc:
            last_error = exc
            time.sleep(delay_seconds)
    if path.exists():
        raise RuntimeError(f"Unable to remove directory after {attempts} attempts: {path}") from last_error


def _move_directory_with_retries(source: Path, target: Path, *, attempts: int = 12, delay_seconds: float = 0.5) -> None:
    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            source.rename(target)
            return
        except (PermissionError, OSError) as exc:
            last_error = exc
            time.sleep(delay_seconds)
    # Fall back to copy/remove. This is slower but avoids transient Windows directory-rename locks.
    try:
        shutil.copytree(source, target)
        _remove_tree_with_retries(source, attempts=attempts, delay_seconds=delay_seconds)
        return
    except Exception as exc:
        raise RuntimeError(f"Unable to move or copy directory: {source} -> {target}") from (last_error or exc)


def _install_reconciled_structures(*, replacement: Path, structures_root: Path, backup: Path) -> None:
    if not replacement.is_dir():
        raise FileNotFoundError(f"Reconciled structures staging directory is missing: {replacement}")

    # Preserve any prior structure export until the replacement has been copied and validated.
    if structures_root.exists():
        if backup.exists():
            _remove_tree_with_retries(backup)
        _move_directory_with_retries(structures_root, backup)

    # A prior interrupted run may already have moved the old structures directory to backup.
    if structures_root.exists():
        _remove_tree_with_retries(structures_root)

    last_error: Exception | None = None
    for _ in range(12):
        try:
            shutil.copytree(replacement, structures_root)
            return
        except (PermissionError, OSError) as exc:
            last_error = exc
            if structures_root.exists():
                _remove_tree_with_retries(structures_root)
            time.sleep(0.5)
    raise RuntimeError(f"Unable to install reconciled structures Parquet directory: {structures_root}") from last_error


def _parquet_control_state(*, duckdb_module: Any, structures_root: Path) -> tuple[int, int, int]:
    if not structures_root.is_dir():
        return (0, 0, 0)
    glob_path = _sql_path(structures_root / "**" / "*.parquet")
    probe = duckdb_module.connect()
    try:
        row = probe.execute(
            f"""
            SELECT
                COUNT(*)::BIGINT AS structure_count,
                COUNT(*) FILTER (WHERE is_current_control)::BIGINT AS control_count,
                COUNT(DISTINCT source_strategy_candidate_id) FILTER (WHERE is_current_control)::BIGINT AS control_candidate_count
            FROM read_parquet('{glob_path}', hive_partitioning=true)
            """
        ).fetchone()
        return (int(row[0]), int(row[1]), int(row[2]))
    finally:
        probe.close()


def run_reconciliation(*, repo_root: Path, output_dir: Path) -> dict[str, Any]:
    import duckdb

    output_dir.mkdir(parents=True, exist_ok=True)
    prior_summary_path, prior = discover_materialization(repo_root)
    cache = prior["cache"]
    cache_root = Path(str(cache["cache_root"]))
    database_path = Path(str(cache["database_path"]))
    checkpoint_path = Path(str(cache["checkpoint_path"]))
    control_path = Path(str((prior.get("inputs") or {})["current_control_rows_path"]))
    controls, control_duplicates = _control_rows(control_path)
    if control_duplicates:
        raise RuntimeError(f"Duplicate current-control candidate IDs: {control_duplicates}")
    if len(controls) != EXPECTED_CONTROLS:
        raise RuntimeError(f"Current-control row count changed: {len(controls)} != {EXPECTED_CONTROLS}")

    print(f"[controls] rows={len(controls):,} signature=order-independent economic legs", flush=True)
    connection = duckdb.connect(str(database_path))
    unmatched_path = output_dir / "signalforge_structure_universe_unmatched_current_controls.csv"
    ambiguous_path = output_dir / "signalforge_structure_universe_ambiguous_current_controls.csv"
    matched_sample_path = output_dir / "signalforge_structure_universe_control_match_sample.jsonl"
    structures_reexported = False
    sample_rows: list[tuple[Any, ...]] = []
    strategy_counts: dict[str, int] = {}
    marked = 0
    marked_candidates = 0
    duplicate_candidates = 0
    unmatched: list[str] = []
    ambiguous: list[tuple[str, int]] = []
    try:
        connection.execute("PRAGMA threads=4")
        connection.execute("DROP TABLE IF EXISTS _control_signatures")
        connection.execute(
            "CREATE TEMP TABLE _control_signatures (source_strategy_candidate_id VARCHAR, control_signature VARCHAR, leg_count INTEGER)"
        )
        connection.executemany("INSERT INTO _control_signatures VALUES (?, ?, ?)", controls)
        connection.execute("DROP TABLE IF EXISTS _materialized_economic_signatures")
        connection.execute(
            """
            CREATE TEMP TABLE _materialized_economic_signatures AS
            SELECT
                l.structure_id,
                l.source_strategy_candidate_id,
                COUNT(*)::INTEGER AS leg_count,
                string_agg(
                    lower(trim(CASE
                        WHEN lower(trim(coalesce(l.action,''))) IN ('buy','bto','buy to open','long','debit') THEN 'buy'
                        WHEN lower(trim(coalesce(l.action,''))) IN ('sell','sto','sell to open','short','credit') THEN 'sell'
                        WHEN lower(trim(coalesce(l.role,''))) LIKE '%short%' THEN 'sell'
                        WHEN lower(trim(coalesce(l.role,''))) LIKE '%long%' THEN 'buy'
                        ELSE lower(trim(coalesce(l.action,'')))
                    END)) || ':' || CAST(abs(coalesce(l.quantity,1)) AS VARCHAR) || ':' || upper(replace(trim(coalesce(l.option_symbol,'')),' ','')),
                    '|' ORDER BY
                    lower(trim(CASE
                        WHEN lower(trim(coalesce(l.action,''))) IN ('buy','bto','buy to open','long','debit') THEN 'buy'
                        WHEN lower(trim(coalesce(l.action,''))) IN ('sell','sto','sell to open','short','credit') THEN 'sell'
                        WHEN lower(trim(coalesce(l.role,''))) LIKE '%short%' THEN 'sell'
                        WHEN lower(trim(coalesce(l.role,''))) LIKE '%long%' THEN 'buy'
                        ELSE lower(trim(coalesce(l.action,'')))
                    END)) || ':' || CAST(abs(coalesce(l.quantity,1)) AS VARCHAR) || ':' || upper(replace(trim(coalesce(l.option_symbol,'')),' ',''))
                ) AS economic_signature
            FROM legs l
            INNER JOIN _control_signatures c
              ON c.source_strategy_candidate_id = l.source_strategy_candidate_id
            GROUP BY l.structure_id, l.source_strategy_candidate_id
            """
        )
        connection.execute("DROP TABLE IF EXISTS _control_matches")
        connection.execute(
            """
            CREATE TEMP TABLE _control_matches AS
            SELECT c.source_strategy_candidate_id, m.structure_id
            FROM _control_signatures c
            JOIN _materialized_economic_signatures m
              ON m.source_strategy_candidate_id = c.source_strategy_candidate_id
             AND m.leg_count = c.leg_count
             AND m.economic_signature = c.control_signature
            """
        )
        match_counts = connection.execute(
            """
            SELECT c.source_strategy_candidate_id, COUNT(m.structure_id) AS match_count
            FROM _control_signatures c
            LEFT JOIN _control_matches m USING (source_strategy_candidate_id)
            GROUP BY c.source_strategy_candidate_id
            """
        ).fetchall()
        unmatched = [cid for cid, count in match_counts if int(count) == 0]
        ambiguous = [(cid, int(count)) for cid, count in match_counts if int(count) > 1]
        unmatched_path.write_text(
            "source_strategy_candidate_id\n" + "".join(f'"{cid}"\n' for cid in unmatched), encoding="utf-8"
        )
        ambiguous_path.write_text(
            "source_strategy_candidate_id,match_count\n"
            + "".join(f'"{cid}",{count}\n' for cid, count in ambiguous), encoding="utf-8"
        )
        print(f"[match] matched={EXPECTED_CONTROLS-len(unmatched):,} unmatched={len(unmatched):,} ambiguous={len(ambiguous):,}", flush=True)
        if unmatched or ambiguous:
            raise RuntimeError(
                f"Control reconciliation failed: unmatched={len(unmatched)} ambiguous={len(ambiguous)}"
            )

        connection.execute("BEGIN TRANSACTION")
        try:
            connection.execute("UPDATE structures SET is_current_control = FALSE")
            connection.execute(
                """
                UPDATE structures AS s
                   SET is_current_control = TRUE
                  FROM _control_matches AS m
                 WHERE s.structure_id = m.structure_id
                """
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise

        marked = int(connection.execute("SELECT COUNT(*) FROM structures WHERE is_current_control").fetchone()[0])
        marked_candidates = int(
            connection.execute(
                "SELECT COUNT(DISTINCT source_strategy_candidate_id) FROM structures WHERE is_current_control"
            ).fetchone()[0]
        )
        duplicate_candidates = int(
            connection.execute(
                """
                SELECT COUNT(*) FROM (
                    SELECT source_strategy_candidate_id
                    FROM structures
                    WHERE is_current_control
                    GROUP BY source_strategy_candidate_id
                    HAVING COUNT(*) <> 1
                )
                """
            ).fetchone()[0]
        )
        if marked != EXPECTED_CONTROLS or marked_candidates != EXPECTED_CONTROLS or duplicate_candidates:
            raise RuntimeError(
                f"Post-update control counts invalid: rows={marked} candidates={marked_candidates} duplicate_candidates={duplicate_candidates}"
            )

        sample_rows = connection.execute(
            """
            SELECT structure_id, source_strategy_candidate_id, strategy, holding_period_days,
                   selected_leg_count, is_current_control
            FROM structures
            WHERE is_current_control
            ORDER BY source_strategy_candidate_id
            LIMIT 100
            """
        ).fetchall()
        strategy_counts = {
            str(strategy): int(count)
            for strategy, count in connection.execute(
                "SELECT strategy, COUNT(*) FROM structures WHERE is_current_control GROUP BY strategy ORDER BY strategy"
            ).fetchall()
        }

        structures_root = cache_root / "parquet" / "structures"
        current_state = _parquet_control_state(duckdb_module=duckdb, structures_root=structures_root)
        exact_existing = current_state == (EXPECTED_STRUCTURES, EXPECTED_CONTROLS, EXPECTED_CONTROLS)
        if exact_existing:
            print("[parquet] existing structures partitions already reconciled; export skipped", flush=True)
        else:
            replacement = cache_root / "parquet" / "structures_reconciled_tmp"
            if replacement.exists():
                _remove_tree_with_retries(replacement)
            connection.execute(
                f"COPY (SELECT * FROM structures) TO '{_sql_path(replacement)}' "
                "(FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (decision_year, strategy), ROW_GROUP_SIZE 100000)"
            )
            connection.execute("CHECKPOINT")
            # Closing DuckDB before manipulating the exported directory releases Windows file handles.
            connection.close()
            connection = None
            backup = cache_root / "parquet" / "structures_pre_control_reconciliation"
            _install_reconciled_structures(
                replacement=replacement,
                structures_root=structures_root,
                backup=backup,
            )
            final_state = _parquet_control_state(duckdb_module=duckdb, structures_root=structures_root)
            if final_state != (EXPECTED_STRUCTURES, EXPECTED_CONTROLS, EXPECTED_CONTROLS):
                raise RuntimeError(
                    "Reconciled structures Parquet validation failed: "
                    f"structures={final_state[0]} controls={final_state[1]} control_candidates={final_state[2]}"
                )
            _remove_tree_with_retries(replacement)
            if backup.exists():
                _remove_tree_with_retries(backup)
            structures_reexported = True
            print("[parquet] reconciled structures partitions installed and validated", flush=True)
    finally:
        if connection is not None:
            connection.close()

    structures_root = cache_root / "parquet" / "structures"
    manifest = _refresh_parquet_manifest(cache_root)
    checkpoint = read_json(checkpoint_path)
    checkpoint.update(
        {
            "completed": True,
            "stage": "complete",
            "current_control_row_count": marked,
            "current_control_candidate_count": marked_candidates,
            "control_reconciliation_schema_version": SCHEMA_VERSION,
            "control_reconciliation_signature": "order_independent_candidate_plus_action_quantity_option_symbol",
            "parquet_manifest_sha256": sha256(cache_root / "parquet_manifest.json"),
        }
    )
    write_json(checkpoint_path, checkpoint)

    with matched_sample_path.open("w", encoding="utf-8") as handle:
        for row in sample_rows:
            handle.write(
                json.dumps(
                    {
                        "structure_id": row[0],
                        "source_strategy_candidate_id": row[1],
                        "strategy": row[2],
                        "holding_period_days": row[3],
                        "selected_leg_count": row[4],
                        "is_current_control": row[5],
                    },
                    sort_keys=True,
                )
                + "\n"
            )

    checks = {
        "prior_structure_count_exact": int(prior.get("materialized_structure_row_count") or 0) == EXPECTED_STRUCTURES,
        "prior_leg_count_exact": int(prior.get("materialized_leg_row_count") or 0) == EXPECTED_LEGS,
        "control_source_count_exact": len(controls) == EXPECTED_CONTROLS,
        "control_source_duplicates_zero": control_duplicates == 0,
        "unmatched_controls_zero": len(unmatched) == 0,
        "ambiguous_controls_zero": len(ambiguous) == 0,
        "one_control_per_candidate": marked_candidates == EXPECTED_CONTROLS and duplicate_candidates == 0,
        "current_controls_all_present": marked == EXPECTED_CONTROLS,
        "candidate_parity_mismatches_zero": int(prior.get("candidate_parity_mismatch_count") or 0) == 0,
        "structures_parquet_exact": _parquet_control_state(duckdb_module=duckdb, structures_root=structures_root)
        == (EXPECTED_STRUCTURES, EXPECTED_CONTROLS, EXPECTED_CONTROLS),
        "canonical_mutation_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    summary = dict(prior)
    summary.update(
        {
            "adapter_type": "all_rule_compliant_structure_universe_control_reconciliation_builder",
            "artifact_type": "signalforge_all_rule_compliant_structure_universe_materialization",
            "schema_version": "signalforge_all_rule_compliant_structure_universe_materialization.v1",
            "is_ready": not blockers,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "checks": {**(prior.get("checks") or {}), **checks},
            "current_control_materialized_count": marked,
            "current_control_missing_count": EXPECTED_CONTROLS - marked,
            "control_reconciliation": {
                "schema_version": SCHEMA_VERSION,
                "prior_summary_path": str(prior_summary_path),
                "signature": "order_independent_candidate_plus_action_quantity_option_symbol",
                "source_control_count": len(controls),
                "matched_control_count": marked,
                "unmatched_control_count": len(unmatched),
                "ambiguous_control_count": len(ambiguous),
                "strategy_counts": strategy_counts,
                "structures_reexported": structures_reexported,
                "candidate_enumeration_rerun": False,
                "leg_generation_rerun": False,
                "windows_safe_directory_install": True,
            },
            "cache": {
                **cache,
                "parquet_file_count": manifest["file_count"],
                "parquet_total_bytes": manifest["total_bytes"],
                "parquet_manifest_path": str(cache_root / "parquet_manifest.json"),
                "checkpoint_path": str(checkpoint_path),
            },
            "paths": {
                "summary_path": str(output_dir / "signalforge_all_rule_compliant_structure_universe_materialization_summary.json"),
                "unmatched_controls_path": str(unmatched_path),
                "ambiguous_controls_path": str(ambiguous_path),
                "matched_sample_path": str(matched_sample_path),
            },
            "recommended_next_action": "build package-level lifecycle outcomes for all materialized alternatives using the validated continuity warehouse",
        }
    )
    write_json(output_dir / "signalforge_all_rule_compliant_structure_universe_materialization_summary.json", summary)
    return summary
