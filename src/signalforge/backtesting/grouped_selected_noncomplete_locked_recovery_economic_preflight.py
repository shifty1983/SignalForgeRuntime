from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from signalforge.backtesting import (
    all_structure_bulk_outcome_parity_preflight as parity,
)
from signalforge.engines.outcomes import (
    multi_expiration_exact_date_coordinated_close as exact_date_engine,
)

SCHEMA_VERSION = (
    "signalforge_grouped_selected_noncomplete_locked_recovery_"
    "economic_preflight.v1_0_11"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_noncomplete_locked_recovery_"
    "economic_preflight"
)

EXPECTED_LOCK_SUMMARY_SHA256 = (
    "e45d173ca0fcb45d1497340618645a915900cd4743ca10e7811e680b9ae66750"
)
EXPECTED_LOCK_SOURCE_SHA256 = (
    "f4003a6016e8a59e6c25db05726c02eac9c1f7040edc926f2eadbabc140dce79"
)
EXPECTED_PARITY_SOURCE_SHA256 = (
    "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
)
EXPECTED_EXACT_DATE_ENGINE_SHA256 = (
    "e035c05d45d539290613b0ed49501949a6e43bce51ec5d08c274fd90011913d7"
)
EXPECTED_BOUNDARY_SUMMARY_SHA256 = (
    "de3da8fcc3dfdc036cbcd1d7fe2f09636dba768d626ffa75e436b5dc2e54eb49"
)
EXPECTED_BOUNDARY_SOURCE_SHA256 = (
    "6df537b4a88d8c30216fd42c381f91303f668122f4cb8b6644dc4b9f1736a49d"
)
EXPECTED_FAILED_V109_SUMMARY_SHA256 = (
    "f13c1dbf927b221a0abefbffbf673178de2ac1166b1d2b9f24684abafb53c178"
)

LOCKED_POLICY_ID = "selected_noncomplete_locked_recovery_v1"
ECONOMIC_POLICY_ID = parity.POLICY_ID
CROSS_LAYER_POLICY_ID = "per_leg_layer_id_priority_exact_date"
SYNTHETIC_LAYER_ID = "L000_SELECTED_LOCKED_CROSS_LAYER"
SYNTHETIC_LAYER_TYPE = "selected_locked_cross_layer"
SYNTHETIC_SOURCE_PATH = (
    "synthetic://signalforge/selected-locked-cross-layer"
)

BRIDGE_LAYER_ID = "L000_SELECTED_LOCKED_EXACT_DATE"
BRIDGE_LAYER_TYPE = "selected_locked_exact_date_bridge"
BRIDGE_SOURCE_PATH = (
    "synthetic://signalforge/selected-locked-exact-date-bridge"
)

EXPECTED_CANDIDATES = 194
EXPECTED_STRUCTURE_LEGS = 430
EXPECTED_INITIAL_PARITY_STRUCTURES = 152
EXPECTED_INITIAL_PARITY_STRUCTURE_LEGS = 346
EXPECTED_INITIAL_PARITY_CONTRACT_ONLY = 42
EXPECTED_POST_PROJECTION_PARITY_STRUCTURES = 194
EXPECTED_POST_PROJECTION_PARITY_STRUCTURE_LEGS = 430
EXPECTED_SAME_EXPIRATION = 152
EXPECTED_MULTI_EXPIRATION = 42
EXPECTED_SAME_FORWARD = 64
EXPECTED_SAME_CROSS_LAYER = 88
EXPECTED_COMMON_LAYER_BRIDGE = 101
EXPECTED_FALLBACK_CROSS_LAYER_BRIDGE = 5
EXPECTED_MULTI_FORWARD = 6
EXPECTED_MULTI_PRIOR = 36
EXPECTED_CURRENT_CONTROLS = 29
EXPECTED_ALTERNATIVES = 165
EXPECTED_ORIGINAL_CONTROL_BASELINE = 63_094
CURRENT_COMPLETE_WINNERS = 4_952
TOTAL_SELECTED_WINNERS = 7_150
CURRENT_NONCOMPLETE_WINNERS = 2_198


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
        writer = csv.DictWriter(
            handle,
            fieldnames=fields,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(
            lambda: handle.read(1024 * 1024),
            b"",
        ):
            digest.update(block)
    return digest.hexdigest()


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _query_dicts(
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


def _drop_scope(
    connection: Any,
    prefix: str,
) -> None:
    for suffix in (
        "planning_outcomes",
        "selected_leg_quotes",
        "selected_exit",
        "leg_quotes",
        "base",
        "legs",
        "structures",
    ):
        connection.execute(
            f"DROP TABLE IF EXISTS {prefix}_{suffix}"
        )


def _latest_ready_lock_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_noncomplete_"
        "policy_recovery_lock_summary.json"
    )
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
        metrics = value.get("metrics") or {}
        assessment = value.get("assessment") or {}
        lock = value.get("lock") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and bool(value.get("policy_selected"))
            and int(
                metrics.get(
                    "combined_recoverable_candidate_count"
                )
                or 0
            )
            == EXPECTED_CANDIDATES
            and int(metrics.get("same_recoverable_count") or 0)
            == EXPECTED_SAME_EXPIRATION
            and int(metrics.get("multi_recoverable_count") or 0)
            == EXPECTED_MULTI_EXPIRATION
            and bool(
                assessment.get(
                    "selected_recovery_economic_preflight_authorized"
                )
            )
            and not bool(
                assessment.get(
                    "outcome_rematerialization_authorized"
                )
            )
            and bool(lock.get("economic_preflight_authorized"))
            and not bool(
                lock.get("outcome_rematerialization_authorized")
            )
            and sha256(path) == EXPECTED_LOCK_SUMMARY_SHA256
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready pinned {filename} satisfied the "
        "economic-preflight contract."
    )


def _verify_source(
    path: Path,
    expected_sha256: str,
    label: str,
) -> None:
    if not path.is_file():
        raise FileNotFoundError(
            f"Required {label} is missing: {path}"
        )
    actual = sha256(path)
    if actual != expected_sha256:
        raise ValueError(
            f"{label} changed: expected {expected_sha256}, "
            f"found {actual}"
        )


def _latest_ready_boundary_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_noncomplete_locked_recovery_"
        "quote_scope_boundary_audit_summary.json"
    )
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
        metrics = value.get("metrics") or {}
        assessment = value.get("assessment") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and clean(metrics.get("boundary_classification"))
            == "parity_scope_drops_exact_bridge_rows"
            and int(
                (
                    metrics.get("pre_engine_direct_match")
                    or {}
                ).get("structure_leg_count")
                or 0
            )
            == EXPECTED_STRUCTURE_LEGS
            and int(
                (
                    metrics.get("post_projection_direct_match")
                    or {}
                ).get("structure_leg_count")
                or 0
            )
            == EXPECTED_STRUCTURE_LEGS
            and bool(
                assessment.get("economic_preflight_fix_authorized")
            )
            and not bool(assessment.get("outcome_merge_authorized"))
            and sha256(path) == EXPECTED_BOUNDARY_SUMMARY_SHA256
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready pinned {filename} satisfied the v1.0.7 contract."
    )


def _latest_failed_v109_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_noncomplete_locked_recovery_"
        "economic_preflight_summary.json"
    )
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
        metrics = value.get("metrics") or {}
        engine = value.get("engine_evidence") or {}
        classifications = engine.get("classification_counts") or {}
        probe = metrics.get("parity_quote_scope_probe_counts") or {}
        if (
            not bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 5
            and int(metrics.get("locked_candidate_count") or 0)
            == EXPECTED_CANDIDATES
            and int(metrics.get("contract_only_count") or 0)
            == EXPECTED_CANDIDATES
            and int(
                classifications.get(
                    "exact_date_missing_one_or_more_legs",
                    0,
                )
            )
            == EXPECTED_CANDIDATES
            and int(probe.get("exact_bridge_structure_count") or 0)
            == EXPECTED_INITIAL_PARITY_STRUCTURES
            and int(
                probe.get("exact_bridge_structure_leg_count")
                or 0
            )
            == EXPECTED_INITIAL_PARITY_STRUCTURE_LEGS
            and int(probe.get("contract_only_planning_count") or 0)
            == EXPECTED_INITIAL_PARITY_CONTRACT_ONLY
            and sha256(path) == EXPECTED_FAILED_V109_SUMMARY_SHA256
        ):
            return path, value
    raise FileNotFoundError(
        f"No pinned failed {filename} satisfied the v1.0.10 contract."
    )


def discover_inputs(
    repo_root: Path,
) -> dict[str, Any]:
    lock_summary_path, lock_summary = (
        _latest_ready_lock_summary(repo_root)
    )
    boundary_summary_path, boundary_summary = (
        _latest_ready_boundary_summary(repo_root)
    )
    failed_v109_summary_path, failed_v109_summary = (
        _latest_failed_v109_summary(repo_root)
    )

    lock_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_noncomplete_policy_recovery_lock.py"
    )
    parity_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "all_structure_bulk_outcome_parity_preflight.py"
    )
    engine_source = (
        repo_root
        / "src/signalforge/engines/outcomes/"
        / "multi_expiration_exact_date_coordinated_close.py"
    )
    boundary_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_noncomplete_locked_recovery_"
        "quote_scope_boundary_audit.py"
    )
    _verify_source(
        lock_source,
        EXPECTED_LOCK_SOURCE_SHA256,
        "locked recovery source",
    )
    _verify_source(
        parity_source,
        EXPECTED_PARITY_SOURCE_SHA256,
        "bulk outcome parity source",
    )
    _verify_source(
        engine_source,
        EXPECTED_EXACT_DATE_ENGINE_SHA256,
        "native exact-date outcome engine",
    )
    _verify_source(
        boundary_source,
        EXPECTED_BOUNDARY_SOURCE_SHA256,
        "quote-scope boundary audit source",
    )

    cache = lock_summary.get("cache") or {}
    candidate_path = Path(
        clean(cache.get("locked_recovery_candidates_path"))
    )
    candidate_hash = clean(
        cache.get("locked_recovery_candidates_sha256")
    )
    if not candidate_path.is_file():
        raise FileNotFoundError(
            f"Locked recovery candidate cache is missing: "
            f"{candidate_path}"
        )
    actual_candidate_hash = sha256(candidate_path)
    if (
        not candidate_hash
        or actual_candidate_hash != candidate_hash
    ):
        raise ValueError(
            "Locked recovery candidate cache changed: "
            f"expected {candidate_hash}, "
            f"found {actual_candidate_hash}"
        )

    structure_summary_path, structure_summary = (
        parity.discover_structure_summary(repo_root)
    )
    continuity_summary_path, continuity_summary = (
        parity.discover_continuity_summary(repo_root)
    )
    rebuild_summary_path, rebuild_summary = (
        parity.discover_clean_rebuild_summary(repo_root)
    )

    structure_cache_root = Path(
        clean(
            (structure_summary.get("cache") or {}).get(
                "cache_root"
            )
        )
    )
    quotes_valid_path = Path(
        clean(
            (continuity_summary.get("paths") or {}).get(
                "quotes_valid"
            )
        )
    )
    baseline_path = Path(
        clean(
            (rebuild_summary.get("paths") or {}).get(
                "scheduled_rows_path"
            )
        )
    )
    if not structure_cache_root.is_dir():
        raise FileNotFoundError(
            f"Structure cache is missing: "
            f"{structure_cache_root}"
        )
    if not quotes_valid_path.is_file():
        raise FileNotFoundError(
            f"Quote cache is missing: {quotes_valid_path}"
        )
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"Control baseline is missing: {baseline_path}"
        )

    return {
        "lock_summary_path": lock_summary_path,
        "lock_summary": lock_summary,
        "boundary_summary_path": boundary_summary_path,
        "boundary_summary": boundary_summary,
        "boundary_source": boundary_source,
        "failed_v109_summary_path": failed_v109_summary_path,
        "failed_v109_summary": failed_v109_summary,
        "lock_source": lock_source,
        "parity_source": parity_source,
        "engine_source": engine_source,
        "candidate_path": candidate_path,
        "structure_summary_path": structure_summary_path,
        "structure_cache_root": structure_cache_root,
        "continuity_summary_path": continuity_summary_path,
        "quotes_valid_path": quotes_valid_path,
        "rebuild_summary_path": rebuild_summary_path,
        "baseline_path": baseline_path,
    }


def _open_connection(
    *,
    inputs: Mapping[str, Any],
    temp_directory: Path,
    threads: int,
    memory_limit: str,
) -> Any:
    import duckdb

    temp_directory.mkdir(
        parents=True,
        exist_ok=True,
    )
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
    parity.create_source_views(
        connection,
        structure_cache=inputs["structure_cache_root"],
        quotes_path=inputs["quotes_valid_path"],
    )
    return connection


def _activate_locked_prescribed_target_projection(
    connection: Any,
) -> dict[str, Any]:
    structure_columns = exact_date_engine.relation_columns(
        connection,
        "structures_all",
    )
    required = {
        "structure_id",
        "decision_date",
        "holding_period_days",
    }
    missing = sorted(required - structure_columns)
    if missing:
        raise ValueError(
            "Structure relation cannot support the locked prescribed-target "
            f"projection; missing columns={missing}"
        )

    connection.execute(
        """
        CREATE TEMP TABLE locked_pre_projection_structures AS
        SELECT * FROM structures_all
        """
    )

    replacements = [
        """
        CAST(
            DATE_DIFF(
                'day',
                CAST(s.decision_date AS DATE),
                CAST(r.selected_close_date AS DATE)
            )
            AS INTEGER
        ) AS holding_period_days
        """.strip(),
    ]
    appended: list[str] = []

    target_sql = (
        "CAST(r.selected_close_date AS DATE) AS target_exit_date"
    )
    if "target_exit_date" in structure_columns:
        replacements.append(target_sql)
    else:
        appended.append(target_sql)

    if "scheduled_target_exit_date" in structure_columns:
        replacements.append(
            "CAST(r.selected_close_date AS DATE) "
            "AS scheduled_target_exit_date"
        )

    replacement_sql = ",\n                   ".join(replacements)
    append_sql = (
        ",\n               " + ",\n               ".join(appended)
        if appended
        else ""
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE locked_prescribed_target_structures AS
        SELECT s.* REPLACE(
                   {replacement_sql}
               ){append_sql}
          FROM locked_pre_projection_structures s
          JOIN reference_selected r USING (structure_id)
        """
    )

    exact_date_engine.drop_relation_if_exists(
        connection,
        "structures_all",
    )
    connection.execute(
        """
        CREATE TEMP VIEW structures_all AS
        SELECT * FROM locked_prescribed_target_structures
        """
    )

    counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT s.structure_id)::BIGINT,
               SUM(CASE
                     WHEN CAST(s.target_exit_date AS DATE)
                          <>CAST(r.selected_close_date AS DATE)
                     THEN 1 ELSE 0
                   END)::BIGINT,
               SUM(CASE
                     WHEN CAST(s.holding_period_days AS INTEGER)
                          <>CAST(
                               DATE_DIFF(
                                   'day',
                                   CAST(s.decision_date AS DATE),
                                   CAST(r.selected_close_date AS DATE)
                               )
                               AS INTEGER
                            )
                     THEN 1 ELSE 0
                   END)::BIGINT
          FROM locked_prescribed_target_structures s
          JOIN reference_selected r USING (structure_id)
        """
    ).fetchone()
    return {
        "projected_structure_count": int(counts[0] or 0),
        "projected_structure_id_count": int(counts[1] or 0),
        "target_exit_date_mismatch_count": int(counts[2] or 0),
        "holding_period_mismatch_count": int(counts[3] or 0),
        "target_exit_date_added":
            "target_exit_date" not in structure_columns,
        "scheduled_target_exit_date_replaced":
            "scheduled_target_exit_date" in structure_columns,
    }


def _install_locked_exact_date_quote_bridge(
    connection: Any,
) -> dict[str, Any]:
    quote_relation = exact_date_engine.resolve_quote_relation(
        connection
    )

    connection.execute(
        f"""
        CREATE TEMP TABLE locked_quote_candidates AS
        SELECT r.structure_id,
               r.selected_leg_count,
               r.selected_recovery_source,
               l.leg_index,
               upper(
                   replace(
                       COALESCE(l.option_symbol,''),
                       ' ',
                       ''
                   )
               ) AS option_symbol_norm,
               r.selected_close_date AS quote_date,
               q.layer_id,
               q.layer_type,
               q.source_path,
               q.bid AS exit_bid,
               q.ask AS exit_ask,
               q.mid AS exit_mid,
               TRY_CAST(
                   regexp_extract(q.layer_id,'L([0-9]+)',1)
                   AS INTEGER
               ) AS numeric_layer_rank,
               CASE
                 WHEN q.mid IS NULL OR ABS(q.mid)<=1e-12
                   THEN NULL
                 ELSE (q.ask-q.bid)/ABS(q.mid)
               END AS relative_spread
          FROM reference_selected r
          JOIN legs_all l USING (structure_id)
          JOIN {quote_relation} q
            ON q.option_symbol_norm=upper(
                   replace(
                       COALESCE(l.option_symbol,''),
                       ' ',
                       ''
                   )
               )
           AND q.quote_date=r.selected_close_date
         WHERE r.coordinated_close_policy_id=
               {sql_literal(LOCKED_POLICY_ID)}
           AND q.bid IS NOT NULL
           AND q.ask IS NOT NULL
           AND q.mid IS NOT NULL
           AND isfinite(q.bid)
           AND isfinite(q.ask)
           AND isfinite(q.mid)
           AND q.bid>=0
           AND q.ask>=q.bid
           AND q.mid>=q.bid-1e-9
           AND q.mid<=q.ask+1e-9
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE locked_layer_leg_quotes AS
        SELECT *
          FROM (
                SELECT q.*,
                       COUNT(*) OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             layer_id
                       )::INTEGER AS physical_row_count,
                       MAX(exit_bid) OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             layer_id
                       )
                       -MIN(exit_bid) OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             layer_id
                       ) AS same_layer_bid_range,
                       MAX(exit_ask) OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             layer_id
                       )
                       -MIN(exit_ask) OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             layer_id
                       ) AS same_layer_ask_range,
                       MAX(exit_mid) OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             layer_id
                       )
                       -MIN(exit_mid) OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             layer_id
                       ) AS same_layer_mid_range,
                       ROW_NUMBER() OVER (
                           PARTITION BY
                             structure_id,
                             leg_index,
                             layer_id
                           ORDER BY
                             source_path,
                             relative_spread,
                             exit_bid,
                             exit_ask,
                             exit_mid
                       ) AS layer_leg_row_number
                  FROM locked_quote_candidates q
               )
         WHERE layer_leg_row_number=1
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE locked_common_layer_ranked AS
        WITH layer_coverage AS (
            SELECT q.structure_id,
                   q.layer_id,
                   ANY_VALUE(q.layer_type) AS layer_type,
                   MIN(q.numeric_layer_rank)
                       AS numeric_layer_rank,
                   MAX(q.relative_spread)
                       AS maximum_relative_spread,
                   COUNT(DISTINCT q.leg_index)::INTEGER
                       AS layer_leg_count,
                   ANY_VALUE(q.selected_leg_count)::INTEGER
                       AS required_leg_count
              FROM locked_layer_leg_quotes q
             GROUP BY 1,2
        )
        SELECT *,
               ROW_NUMBER() OVER (
                   PARTITION BY structure_id
                   ORDER BY
                     COALESCE(numeric_layer_rank,999),
                     layer_id,
                     maximum_relative_spread
               ) AS common_layer_row_number
          FROM layer_coverage
         WHERE layer_leg_count=required_leg_count
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE locked_chosen_common_layer AS
        SELECT *
          FROM locked_common_layer_ranked
         WHERE common_layer_row_number=1
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE locked_cross_layer_ranked AS
        SELECT q.*,
               ROW_NUMBER() OVER (
                   PARTITION BY structure_id,leg_index
                   ORDER BY
                     COALESCE(numeric_layer_rank,999),
                     layer_id,
                     source_path,
                     relative_spread,
                     exit_bid,
                     exit_ask,
                     exit_mid
               ) AS cross_layer_row_number
          FROM locked_layer_leg_quotes q
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE locked_selected_quote_rows AS
        SELECT q.structure_id,
               q.leg_index,
               q.option_symbol_norm,
               q.quote_date,
               q.layer_id AS original_layer_id,
               q.layer_type AS original_layer_type,
               q.source_path AS original_source_path,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               'common_layer' AS direct_selection_mode
          FROM locked_layer_leg_quotes q
          JOIN locked_chosen_common_layer c
            ON q.structure_id=c.structure_id
           AND q.layer_id=c.layer_id
         WHERE q.selected_recovery_source<>
               'deterministic_cross_layer_exact_date'

        UNION ALL

        SELECT q.structure_id,
               q.leg_index,
               q.option_symbol_norm,
               q.quote_date,
               q.layer_id AS original_layer_id,
               q.layer_type AS original_layer_type,
               q.source_path AS original_source_path,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               CASE
                 WHEN q.selected_recovery_source=
                          'deterministic_cross_layer_exact_date'
                   THEN 'per_leg_layer_priority_locked_cross_layer'
                 ELSE 'per_leg_layer_priority_no_common_layer_fallback'
               END AS direct_selection_mode
          FROM locked_cross_layer_ranked q
          LEFT JOIN locked_chosen_common_layer c
            USING (structure_id)
         WHERE q.cross_layer_row_number=1
           AND (
             q.selected_recovery_source=
                 'deterministic_cross_layer_exact_date'
             OR c.structure_id IS NULL
           )
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE locked_quote_identity_ranked AS
        SELECT q.*,
               COUNT(*) OVER (
                   PARTITION BY option_symbol_norm,quote_date
               )::INTEGER AS request_row_count,
               COUNT(
                   DISTINCT
                   COALESCE(CAST(exit_bid AS VARCHAR),'NULL')
                   ||'|'||
                   COALESCE(CAST(exit_ask AS VARCHAR),'NULL')
                   ||'|'||
                   COALESCE(CAST(exit_mid AS VARCHAR),'NULL')
               ) OVER (
                   PARTITION BY option_symbol_norm,quote_date
               )::INTEGER AS distinct_price_tuple_count,
               ROW_NUMBER() OVER (
                   PARTITION BY option_symbol_norm,quote_date
                   ORDER BY
                     original_layer_id,
                     original_source_path,
                     exit_bid,
                     exit_ask,
                     exit_mid
               ) AS identity_row_number
          FROM locked_selected_quote_rows q
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE locked_quote_identity AS
        SELECT option_symbol_norm,
               quote_date,
               original_layer_id,
               original_layer_type,
               original_source_path,
               exit_bid,
               exit_ask,
               exit_mid,
               request_row_count,
               distinct_price_tuple_count
          FROM locked_quote_identity_ranked
         WHERE identity_row_number=1
        """
    )

    connection.execute(
        f"""
        CREATE TEMP TABLE locked_bridge_original_quotes AS
        SELECT * FROM {quote_relation}
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE locked_bridge_synthetic_quotes AS
        SELECT * EXCLUDE(match_row_number)
          FROM (
                SELECT q.* REPLACE(
                           {sql_literal(BRIDGE_LAYER_ID)}
                               AS layer_id,
                           {sql_literal(BRIDGE_LAYER_TYPE)}
                               AS layer_type,
                           {sql_literal(BRIDGE_SOURCE_PATH)}
                               AS source_path
                       ),
                       ROW_NUMBER() OVER (
                           PARTITION BY
                             q.option_symbol_norm,
                             q.quote_date
                           ORDER BY
                             q.layer_id,
                             q.source_path,
                             q.bid,
                             q.ask,
                             q.mid
                       ) AS match_row_number
                  FROM locked_bridge_original_quotes q
                  JOIN locked_quote_identity r
                    ON q.option_symbol_norm=r.option_symbol_norm
                   AND q.quote_date=r.quote_date
                   AND q.layer_id=r.original_layer_id
                   AND q.source_path=r.original_source_path
                   AND ABS(q.bid-r.exit_bid)<=1e-9
                   AND ABS(q.ask-r.exit_ask)<=1e-9
                   AND ABS(q.mid-r.exit_mid)<=1e-9
               )
         WHERE match_row_number=1
        """
    )

    quote_contract_columns = {
        "layer_id",
        "layer_type",
        "source_path",
        "option_symbol_norm",
        "quote_date",
        "bid",
        "ask",
        "mid",
    }
    relation_column_rows = connection.execute(
        """
        SELECT table_name,
               list(column_name ORDER BY ordinal_position)
          FROM information_schema.columns
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    available_quote_relations = []
    for relation_name_raw, columns_raw in relation_column_rows:
        relation_name = clean(relation_name_raw)
        columns = {clean(value) for value in (columns_raw or [])}
        if (
            quote_contract_columns.issubset(columns)
            and not relation_name.startswith("locked_")
            and not relation_name.startswith("core_")
        ):
            available_quote_relations.append(relation_name)
    if quote_relation not in available_quote_relations:
        available_quote_relations.append(quote_relation)
    available_quote_relations = sorted(
        set(available_quote_relations)
    )

    bridged_relations: list[str] = []
    for relation_name in available_quote_relations:
        snapshot_name = (
            "locked_bridge_original_" + relation_name
        )
        if relation_name == quote_relation:
            connection.execute(
                f"""
                CREATE TEMP TABLE {snapshot_name} AS
                SELECT * FROM locked_bridge_original_quotes
                """
            )
        else:
            connection.execute(
                f"""
                CREATE TEMP TABLE {snapshot_name} AS
                SELECT * FROM {relation_name}
                """
            )
        exact_date_engine.drop_relation_if_exists(
            connection,
            relation_name,
        )
        connection.execute(
            f"""
            CREATE TEMP VIEW {relation_name} AS
            SELECT * FROM {snapshot_name}
            UNION ALL BY NAME
            SELECT * FROM locked_bridge_synthetic_quotes
            """
        )
        bridged_relations.append(relation_name)

    counts = connection.execute(
        """
        SELECT
          (SELECT SUM(selected_leg_count)
             FROM reference_selected
            WHERE coordinated_close_policy_id=
                  'selected_noncomplete_locked_recovery_v1')::BIGINT,
          (SELECT COUNT(*)
             FROM locked_selected_quote_rows)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM locked_selected_quote_rows)::BIGINT,
          (SELECT COUNT(DISTINCT (
                       structure_id,
                       leg_index
                   ))
             FROM locked_selected_quote_rows)::BIGINT,
          (SELECT COUNT(*)
             FROM locked_quote_identity_ranked
            WHERE distinct_price_tuple_count<>1)::BIGINT,
          (SELECT COUNT(*)
             FROM locked_layer_leg_quotes
            WHERE physical_row_count>1
              AND (
                same_layer_bid_range>1e-9
                OR same_layer_ask_range>1e-9
                OR same_layer_mid_range>1e-9
              ))::BIGINT,
          (SELECT COUNT(*)
             FROM locked_bridge_synthetic_quotes)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM locked_selected_quote_rows
            WHERE direct_selection_mode='common_layer')::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM locked_selected_quote_rows
            WHERE direct_selection_mode=
                  'per_leg_layer_priority_locked_cross_layer')::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM locked_selected_quote_rows
            WHERE direct_selection_mode=
                  'per_leg_layer_priority_no_common_layer_fallback')::BIGINT,
          (SELECT COUNT(*)
             FROM (
                   SELECT structure_id
                     FROM locked_selected_quote_rows
                    WHERE direct_selection_mode LIKE
                          'per_leg_layer_priority%'
                    GROUP BY 1
                   HAVING COUNT(DISTINCT original_layer_id)<=1
                  ))::BIGINT,
          (SELECT COUNT(*)
             FROM (
                   SELECT structure_id,leg_index,COUNT(*) AS row_count
                     FROM locked_selected_quote_rows
                    GROUP BY 1,2
                   HAVING COUNT(*)<>1
                  ))::BIGINT
        """
    ).fetchone()

    return {
        "required_structure_leg_count": int(counts[0] or 0),
        "selected_quote_row_count": int(counts[1] or 0),
        "selected_structure_count": int(counts[2] or 0),
        "selected_structure_leg_count": int(counts[3] or 0),
        "price_conflict_row_count": int(counts[4] or 0),
        "same_layer_duplicate_price_conflict_count":
            int(counts[5] or 0),
        "synthetic_quote_count": int(counts[6] or 0),
        "common_layer_structure_count": int(counts[7] or 0),
        "locked_cross_layer_structure_count":
            int(counts[8] or 0),
        "fallback_cross_layer_structure_count":
            int(counts[9] or 0),
        "cross_layer_structure_count":
            int(counts[8] or 0) + int(counts[9] or 0),
        "cross_layer_single_layer_violation_count":
            int(counts[10] or 0),
        "selected_structure_leg_duplicate_count":
            int(counts[11] or 0),
        "active_quote_relation": quote_relation,
        "bridged_quote_relations": bridged_relations,
    }


def _probe_locked_parity_quote_scope(
    connection: Any,
    *,
    prefix: str = "locked_bridge_probe",
    build_scope: bool = True,
    drop_after: bool = True,
) -> dict[str, Any]:
    if build_scope:
        _drop_scope(connection, prefix)
        parity.build_scope_tables(
            connection,
            prefix=prefix,
            structure_filter_sql="TRUE",
        )
    leg_quotes_relation = f"{prefix}_leg_quotes"
    planning_relation = f"{prefix}_planning_outcomes"

    counts = connection.execute(
        f"""
        SELECT
          (
            SELECT COUNT(*)::BIGINT
              FROM {leg_quotes_relation} q
              JOIN reference_selected r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
               AND q.layer_id={sql_literal(BRIDGE_LAYER_ID)}
          ),
          (
            SELECT COUNT(DISTINCT q.structure_id)::BIGINT
              FROM {leg_quotes_relation} q
              JOIN reference_selected r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
               AND q.layer_id={sql_literal(BRIDGE_LAYER_ID)}
          ),
          (
            SELECT COUNT(DISTINCT (
                       q.structure_id,
                       q.leg_index
                   ))::BIGINT
              FROM {leg_quotes_relation} q
              JOIN reference_selected r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
               AND q.layer_id={sql_literal(BRIDGE_LAYER_ID)}
          ),
          (
            SELECT COUNT(*)::BIGINT
              FROM {planning_relation}
             WHERE data_state='multi_expiration_contract_only'
          ),
          (
            SELECT COUNT(*)::BIGINT
              FROM {planning_relation}
             WHERE selected_exit_date IS NULL
          ),
          (
            SELECT COUNT(DISTINCT q.structure_id)::BIGINT
              FROM {leg_quotes_relation} q
              JOIN reference_selected r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
               AND q.layer_id={sql_literal(BRIDGE_LAYER_ID)}
               AND r.geometry='same_expiration'
          ),
          (
            SELECT COUNT(DISTINCT q.structure_id)::BIGINT
              FROM {leg_quotes_relation} q
              JOIN reference_selected r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
               AND q.layer_id={sql_literal(BRIDGE_LAYER_ID)}
               AND r.geometry='multi_expiration'
          ),
          (
            SELECT COUNT(*)::BIGINT
              FROM {planning_relation} p
              JOIN reference_selected r USING (structure_id)
             WHERE p.data_state='multi_expiration_contract_only'
               AND r.geometry='same_expiration'
          ),
          (
            SELECT COUNT(*)::BIGINT
              FROM {planning_relation} p
              JOIN reference_selected r USING (structure_id)
             WHERE p.data_state='multi_expiration_contract_only'
               AND r.geometry='multi_expiration'
          )
        """
    ).fetchone()

    relation_names = [
        clean(row[0])
        for row in connection.execute(
            """
            SELECT table_name
              FROM information_schema.tables
             WHERE table_name LIKE 'locked_bridge_original_%'
                OR table_name IN ('quotes_valid','quotes_all')
             ORDER BY table_name
            """
        ).fetchall()
    ]
    result = {
        "exact_bridge_quote_row_count": int(counts[0] or 0),
        "exact_bridge_structure_count": int(counts[1] or 0),
        "exact_bridge_structure_leg_count": int(counts[2] or 0),
        "contract_only_planning_count": int(counts[3] or 0),
        "missing_selected_exit_planning_count": int(counts[4] or 0),
        "same_expiration_exact_structure_count": int(counts[5] or 0),
        "multi_expiration_exact_structure_count": int(counts[6] or 0),
        "same_expiration_contract_only_count": int(counts[7] or 0),
        "multi_expiration_contract_only_count": int(counts[8] or 0),
        "visible_quote_relations": relation_names,
    }
    if drop_after:
        _drop_scope(connection, prefix)
    return result


def _build_scope_with_post_projection_bridge(
    connection: Any,
    *,
    prefix: str,
    structure_filter_sql: str,
    state: dict[str, Any],
) -> None:
    call_count = int(state.get("scope_call_count") or 0)
    if call_count == 0:
        state["bridge_counts"] = (
            _install_locked_exact_date_quote_bridge(
                connection
            )
        )

    parity.build_scope_tables(
        connection,
        prefix=prefix,
        structure_filter_sql=structure_filter_sql,
    )

    if call_count == 0:
        state["parity_probe_counts"] = (
            _probe_locked_parity_quote_scope(
                connection,
                prefix=prefix,
                build_scope=False,
                drop_after=False,
            )
        )
        probe = state["parity_probe_counts"]
        if (
            int(probe["exact_bridge_structure_count"])
            != EXPECTED_POST_PROJECTION_PARITY_STRUCTURES
            or int(
                probe[
                    "exact_bridge_structure_leg_count"
                ]
            )
            != EXPECTED_POST_PROJECTION_PARITY_STRUCTURE_LEGS
            or int(
                probe[
                    "same_expiration_exact_structure_count"
                ]
            )
            != EXPECTED_SAME_EXPIRATION
            or int(
                probe[
                    "multi_expiration_exact_structure_count"
                ]
            )
            != EXPECTED_MULTI_EXPIRATION
        ):
            raise RuntimeError(
                "Post-projection parity quote bridge failed: "
                + json.dumps(probe, sort_keys=True)
            )

    state["scope_call_count"] = call_count + 1


def run_preflight(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
) -> dict[str, Any]:
    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    inputs = discover_inputs(repo_root)
    if (
        clean(ECONOMIC_POLICY_ID) != clean(parity.POLICY_ID)
        or clean(ECONOMIC_POLICY_ID) == clean(LOCKED_POLICY_ID)
    ):
        raise RuntimeError(
            "Invalid native policy separation: coordinated-close labels "
            "must remain locked while economic scope uses parity.POLICY_ID."
        )

    cache_key = hashlib.sha256(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "lock_summary_sha256":
                    sha256(inputs["lock_summary_path"]),
                "lock_source_sha256":
                    sha256(inputs["lock_source"]),
                "boundary_summary_sha256":
                    sha256(inputs["boundary_summary_path"]),
                "boundary_source_sha256":
                    sha256(inputs["boundary_source"]),
                "failed_v109_summary_sha256":
                    sha256(inputs["failed_v109_summary_path"]),
                "native_economic_policy_id":
                    ECONOMIC_POLICY_ID,
                "parity_source_sha256":
                    sha256(inputs["parity_source"]),
                "engine_source_sha256":
                    sha256(inputs["engine_source"]),
                "candidate_sha256":
                    sha256(inputs["candidate_path"]),
                "quotes_sha256":
                    sha256(inputs["quotes_valid_path"]),
                "baseline_sha256":
                    sha256(inputs["baseline_path"]),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_noncomplete_locked_recovery_"
        "economic_preflight_cache"
        / cache_key
    )
    cache_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(
        f"[cache] key={cache_key} root={cache_root}",
        flush=True,
    )
    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print(
        "[parity] rebuilding original current-control outcomes",
        flush=True,
    )
    baseline_stats = parity.load_baseline(
        connection,
        inputs["baseline_path"],
    )
    parity.build_scope_tables(
        connection,
        prefix="control",
        structure_filter_sql="is_current_control",
    )
    connection.execute(
        "CREATE TEMP TABLE control_mismatches AS "
        + parity.mismatch_sql("control")
    )
    mismatch_rows = connection.execute(
        """
        SELECT mismatch_reason,COUNT(*)::BIGINT
          FROM control_mismatches
         WHERE mismatch_reason IS NOT NULL
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    mismatch_reason_counts = {
        clean(reason): int(count)
        for reason, count in mismatch_rows
    }
    original_control_mismatch_count = sum(
        mismatch_reason_counts.values()
    )
    baseline_overlap_count = int(
        connection.execute(
            """
            SELECT COUNT(*)
              FROM control_mismatches
             WHERE structure_id IS NOT NULL
            """
        ).fetchone()[0]
    )
    _drop_scope(connection, "control")

    print(
        "[policy] loading 194 locked recovery candidates",
        flush=True,
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE locked_candidates AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["candidate_path"].as_posix())}
          )
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE reference_selected AS
        WITH leg_geometry AS (
            SELECT l.structure_id,
                   COUNT(DISTINCT l.leg_index)::INTEGER
                       AS selected_leg_count,
                   MIN(CAST(l.expiration AS DATE))::DATE
                       AS earliest_expiration,
                   MAX(CAST(l.expiration AS DATE))::DATE
                       AS latest_expiration
              FROM legs_all l
              JOIN locked_candidates c USING (structure_id)
             GROUP BY 1
        )
        SELECT
          c.* EXCLUDE (earliest_expiration),
          {sql_literal(LOCKED_POLICY_ID)}
              AS coordinated_close_policy_id,
          CASE
            WHEN c.prescribed_close_date
                     <c.scheduled_target_exit_date
              THEN 'prior_common_date'
            WHEN c.prescribed_close_date
                     =c.scheduled_target_exit_date
              THEN 'exact_target'
            WHEN c.prescribed_close_date
                     >c.scheduled_target_exit_date
              THEN 'forward_common_date'
            ELSE NULL
          END AS close_source,
          c.prescribed_close_date
              AS selected_close_date,
          g.selected_leg_count,
          g.earliest_expiration,
          g.latest_expiration
        FROM locked_candidates c
        JOIN leg_geometry g USING (structure_id)
        """
    )

    source_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN geometry='same_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN geometry='multi_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_recovery_source=
                                  'forward_extension_common_layer'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_recovery_source=
                                  'deterministic_cross_layer_exact_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_recovery_source=
                                  'forward_extension_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_recovery_source=
                                  'bounded_prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN is_current_control
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN NOT is_current_control
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_close_date IS NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_close_date>=earliest_expiration
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN latest_expiration IS NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN latest_expiration<earliest_expiration
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN close_source IS NULL
                              OR close_source NOT IN (
                                  'exact_target',
                                  'forward_common_date',
                                  'prior_common_date'
                              )
                        THEN 1 ELSE 0 END)::BIGINT
          FROM reference_selected
        """
    ).fetchone()

    print(
        "[scope] projecting prescribed close as economic target",
        flush=True,
    )
    target_projection_counts = (
        _activate_locked_prescribed_target_projection(
            connection
        )
    )

    bridge_scope_state: dict[str, Any] = {
        "scope_call_count": 0,
    }

    def build_scope_tables_with_locked_bridge(
        callback_connection: Any,
        *,
        prefix: str,
        structure_filter_sql: str,
    ) -> None:
        _build_scope_with_post_projection_bridge(
            callback_connection,
            prefix=prefix,
            structure_filter_sql=structure_filter_sql,
            state=bridge_scope_state,
        )

    print(
        "[outcomes] running native exact-date economic engine "
        "with post-projection quote bridge",
        flush=True,
    )
    engine_result = exact_date_engine.build_native_scope(
        connection,
        build_scope_tables=build_scope_tables_with_locked_bridge,
        drop_scope=_drop_scope,
        coordinated_policy_id=LOCKED_POLICY_ID,
        economic_policy_id=ECONOMIC_POLICY_ID,
        reference_policy_id=CROSS_LAYER_POLICY_ID,
        synthetic_layer_id=SYNTHETIC_LAYER_ID,
        synthetic_layer_type=SYNTHETIC_LAYER_TYPE,
        synthetic_source_path=SYNTHETIC_SOURCE_PATH,
        initial_prefix="locked_initial",
        final_prefix="locked_final",
    )
    bridge_counts = dict(
        bridge_scope_state.get("bridge_counts") or {}
    )
    parity_probe_counts = dict(
        bridge_scope_state.get("parity_probe_counts") or {}
    )
    if (
        int(bridge_scope_state.get("scope_call_count") or 0)
        != 2
        or not bridge_counts
        or not parity_probe_counts
    ):
        raise RuntimeError(
            "Native scope callback did not produce complete "
            "post-projection bridge evidence."
        )

    connection.execute(
        f"""
        CREATE TEMP VIEW locked_recovery_outcomes AS
        SELECT
          n.*,
          c.geometry AS locked_recovery_geometry,
          c.policy_id AS geometry_policy_id,
          c.root_cause,
          c.selected_recovery_source,
          c.scheduled_target_exit_date,
          c.prescribed_close_date,
          c.signed_close_displacement_days,
          c.forward_displacement_days,
          c.prior_calendar_days,
          c.holding_period_shortfall_fraction,
          c.is_current_control
              AS locked_candidate_is_current_control,
          CASE
            WHEN EXISTS (
                 SELECT 1
                   FROM locked_selected_quote_rows q
                  WHERE q.structure_id=c.structure_id
                    AND q.direct_selection_mode=
                        'per_leg_layer_priority_locked_cross_layer'
                 )
              THEN 'direct_cross_layer_bridge'
            WHEN EXISTS (
                 SELECT 1
                   FROM locked_selected_quote_rows q
                  WHERE q.structure_id=c.structure_id
                    AND q.direct_selection_mode=
                        'per_leg_layer_priority_no_common_layer_fallback'
                 )
              THEN 'direct_cross_layer_fallback_bridge'
            ELSE 'direct_common_layer_bridge'
          END AS locked_original_provenance_mode,
          {sql_literal(LOCKED_POLICY_ID)}
              AS locked_recovery_label_source
        FROM core_native_outcomes_enriched n
        JOIN locked_candidates c USING (structure_id)
        """
    )

    outcome_path = (
        cache_root
        / "signalforge_selected_noncomplete_locked_"
        "recovery_outcomes.parquet"
    )
    temporary_outcome_path = outcome_path.with_name(
        outcome_path.name + ".tmp"
    )
    if temporary_outcome_path.exists():
        temporary_outcome_path.unlink()
    connection.execute(
        f"""
        COPY (
          SELECT *
            FROM locked_recovery_outcomes
           ORDER BY structure_id
        ) TO {sql_literal(temporary_outcome_path.as_posix())}
        (
          FORMAT PARQUET,
          COMPRESSION ZSTD,
          ROW_GROUP_SIZE 100000
        )
        """
    )
    os.replace(
        temporary_outcome_path,
        outcome_path,
    )

    lineage_path = (
        cache_root
        / "signalforge_selected_noncomplete_locked_"
        "recovery_quote_lineage.parquet"
    )
    temporary_lineage_path = lineage_path.with_name(
        lineage_path.name + ".tmp"
    )
    if temporary_lineage_path.exists():
        temporary_lineage_path.unlink()
    connection.execute(
        f"""
        COPY (
          SELECT *,
                 {sql_literal(BRIDGE_LAYER_ID)}
                     AS synthetic_layer_id,
                 {sql_literal(BRIDGE_LAYER_TYPE)}
                     AS synthetic_layer_type,
                 {sql_literal(BRIDGE_SOURCE_PATH)}
                     AS synthetic_source_path,
                 {sql_literal(CROSS_LAYER_POLICY_ID)}
                     AS provenance_policy_id
            FROM locked_selected_quote_rows
           ORDER BY structure_id,leg_index
        ) TO {sql_literal(temporary_lineage_path.as_posix())}
        (
          FORMAT PARQUET,
          COMPRESSION ZSTD,
          ROW_GROUP_SIZE 100000
        )
        """
    )
    os.replace(
        temporary_lineage_path,
        lineage_path,
    )

    state_rows = connection.execute(
        """
        SELECT data_state,COUNT(*)::BIGINT
          FROM locked_recovery_outcomes
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    state_counts = {
        clean(state): int(count)
        for state, count in state_rows
    }
    complete_count = int(
        state_counts.get("complete", 0)
    )

    metrics = connection.execute(
        """
        SELECT
          COUNT(*)::BIGINT,
          COUNT(DISTINCT structure_id)::BIGINT,
          SUM(CASE WHEN data_state='complete'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state<>'complete'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN selected_exit_date
                              <>prescribed_close_date
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN selected_exit_date IS NULL
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN selected_exit_date
                              >=original_earliest_expiration
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state=
                    'partial_missing_target_through_forward_common_date'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state=
                    'multi_expiration_contract_only'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete' AND (
                    entry_net_executable_debit IS NULL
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
                   )
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN exact_date_layer_state
                              <>'exact_same_layer_common'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN exact_date_layer_state=
                              'exact_date_missing_one_or_more_legs'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN locked_candidate_is_current_control
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN NOT locked_candidate_is_current_control
                   THEN 1 ELSE 0 END)::BIGINT
        FROM locked_recovery_outcomes
        """
    ).fetchone()

    lineage_metrics = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               COUNT(DISTINCT (
                   structure_id,
                   leg_index
               ))::BIGINT,
               SUM(CASE WHEN quote_date IS NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN exit_bid IS NULL
                              OR exit_ask IS NULL
                              OR exit_mid IS NULL
                              OR exit_bid<0
                              OR exit_ask<exit_bid
                              OR exit_mid<exit_bid-1e-9
                              OR exit_mid>exit_ask+1e-9
                        THEN 1 ELSE 0 END)::BIGINT,
               COUNT(DISTINCT CASE
                 WHEN direct_selection_mode LIKE
                          'per_leg_layer_priority%'
                   THEN structure_id END)::BIGINT,
               COUNT(DISTINCT CASE
                 WHEN direct_selection_mode='common_layer'
                   THEN structure_id END)::BIGINT
          FROM locked_selected_quote_rows
        """
    ).fetchone()

    state_report = [
        {
            "data_state": state,
            "structure_count": count,
            "fraction_of_locked_candidates":
                count / EXPECTED_CANDIDATES,
        }
        for state, count in state_counts.items()
    ]
    geometry_report = _query_dicts(
        connection,
        """
        SELECT locked_recovery_geometry,
               selected_recovery_source,
               exact_date_layer_state,
               exact_date_provenance_mode,
               COUNT(*)::BIGINT
                   AS locked_candidate_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state<>'complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS noncomplete_outcome_count,
               AVG(CASE WHEN data_state='complete'
                        THEN net_pnl_per_contract_dollars END)
                   AS average_net_pnl_per_contract_dollars,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_net_executable_adjusted_return,
               AVG(CASE WHEN data_state='complete'
                              AND net_pnl_per_contract_dollars>0
                        THEN 1.0
                        WHEN data_state='complete'
                        THEN 0.0 END)
                   AS positive_outcome_fraction
          FROM locked_recovery_outcomes
         GROUP BY 1,2,3,4
         ORDER BY 1,2,3,4
        """,
    )
    year_report = _query_dicts(
        connection,
        """
        SELECT decision_year,
               locked_recovery_geometry,
               selected_recovery_source,
               COUNT(*)::BIGINT
                   AS locked_candidate_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*)
                   AS complete_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_net_executable_adjusted_return
          FROM locked_recovery_outcomes
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    strategy_report = _query_dicts(
        connection,
        """
        SELECT strategy,
               holding_period_days,
               locked_recovery_geometry,
               selected_recovery_source,
               COUNT(*)::BIGINT
                   AS locked_candidate_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*)
                   AS complete_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_net_executable_adjusted_return
          FROM locked_recovery_outcomes
         GROUP BY 1,2,3,4
         ORDER BY locked_candidate_count DESC,1,2,3,4
        """,
    )
    candidate_type_report = _query_dicts(
        connection,
        """
        SELECT CASE
                 WHEN locked_candidate_is_current_control
                   THEN 'current_control'
                 ELSE 'expanded_alternative'
               END AS candidate_type,
               locked_recovery_geometry,
               selected_recovery_source,
               COUNT(*)::BIGINT
                   AS locked_candidate_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*)
                   AS complete_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_net_executable_adjusted_return
          FROM locked_recovery_outcomes
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )

    paths = {
        "state_counts":
            output_dir
            / "signalforge_locked_recovery_economic_state_counts.csv",
        "by_geometry_and_source":
            output_dir
            / "signalforge_locked_recovery_economics_by_geometry_source.csv",
        "by_year":
            output_dir
            / "signalforge_locked_recovery_economics_by_year.csv",
        "by_strategy":
            output_dir
            / "signalforge_locked_recovery_economics_by_strategy.csv",
        "by_candidate_type":
            output_dir
            / "signalforge_locked_recovery_economics_by_candidate_type.csv",
    }
    write_csv(paths["state_counts"], state_report)
    write_csv(
        paths["by_geometry_and_source"],
        geometry_report,
    )
    write_csv(paths["by_year"], year_report)
    write_csv(
        paths["by_strategy"],
        strategy_report,
    )
    write_csv(
        paths["by_candidate_type"],
        candidate_type_report,
    )

    classification_counts = dict(
        engine_result.get(
            "classification_counts",
            {},
        )
    )
    synthetic_counts = dict(
        engine_result.get(
            "synthetic_counts",
            {},
        )
    )

    checks = {
        "native_policy_separation_exact":
            clean(ECONOMIC_POLICY_ID) == clean(parity.POLICY_ID)
            and clean(ECONOMIC_POLICY_ID) != clean(LOCKED_POLICY_ID),
        "lock_summary_exact":
            sha256(inputs["lock_summary_path"])
            == EXPECTED_LOCK_SUMMARY_SHA256,
        "lock_source_exact":
            sha256(inputs["lock_source"])
            == EXPECTED_LOCK_SOURCE_SHA256,
        "boundary_summary_exact":
            sha256(inputs["boundary_summary_path"])
            == EXPECTED_BOUNDARY_SUMMARY_SHA256,
        "boundary_source_exact":
            sha256(inputs["boundary_source"])
            == EXPECTED_BOUNDARY_SOURCE_SHA256,
        "failed_v109_summary_exact":
            sha256(inputs["failed_v109_summary_path"])
            == EXPECTED_FAILED_V109_SUMMARY_SHA256,
        "parity_source_exact":
            sha256(inputs["parity_source"])
            == EXPECTED_PARITY_SOURCE_SHA256,
        "exact_date_engine_exact":
            sha256(inputs["engine_source"])
            == EXPECTED_EXACT_DATE_ENGINE_SHA256,
        "candidate_rows_exact":
            int(source_counts[0])
            == EXPECTED_CANDIDATES,
        "candidate_ids_unique":
            int(source_counts[1])
            == EXPECTED_CANDIDATES,
        "candidate_geometry_counts_exact":
            int(source_counts[2])
            == EXPECTED_SAME_EXPIRATION
            and int(source_counts[3])
            == EXPECTED_MULTI_EXPIRATION,
        "candidate_recovery_source_counts_exact":
            int(source_counts[4])
            == EXPECTED_SAME_FORWARD
            and int(source_counts[5])
            == EXPECTED_SAME_CROSS_LAYER
            and int(source_counts[6])
            == EXPECTED_MULTI_FORWARD
            and int(source_counts[7])
            == EXPECTED_MULTI_PRIOR,
        "candidate_type_counts_exact":
            int(source_counts[8])
            == EXPECTED_CURRENT_CONTROLS
            and int(source_counts[9])
            == EXPECTED_ALTERNATIVES,
        "candidate_dates_complete":
            int(source_counts[10] or 0) == 0,
        "candidate_dates_before_expiration":
            int(source_counts[11] or 0) == 0,
        "candidate_latest_expiration_complete":
            int(source_counts[12] or 0) == 0,
        "candidate_expiration_order_valid":
            int(source_counts[13] or 0) == 0,
        "candidate_close_source_vocabulary_exact":
            int(source_counts[14] or 0) == 0,
        "prescribed_target_structure_count_exact":
            int(
                target_projection_counts[
                    "projected_structure_count"
                ]
            )
            == EXPECTED_CANDIDATES
            and int(
                target_projection_counts[
                    "projected_structure_id_count"
                ]
            )
            == EXPECTED_CANDIDATES,
        "prescribed_target_dates_exact":
            int(
                target_projection_counts[
                    "target_exit_date_mismatch_count"
                ]
            )
            == 0,
        "prescribed_target_holding_periods_exact":
            int(
                target_projection_counts[
                    "holding_period_mismatch_count"
                ]
            )
            == 0,
        "outcome_rows_exact":
            int(metrics[0]) == EXPECTED_CANDIDATES,
        "outcome_ids_unique":
            int(metrics[1]) == EXPECTED_CANDIDATES,
        "complete_and_noncomplete_balance":
            int(metrics[2]) + int(metrics[3])
            == EXPECTED_CANDIDATES,
        "selected_exit_date_exact":
            int(metrics[4] or 0) == 0,
        "selected_exit_date_complete":
            int(metrics[5] or 0) == 0,
        "selected_dates_before_expiration":
            int(metrics[6] or 0) == 0,
        "missing_common_date_zero":
            int(metrics[7] or 0) == 0,
        "contract_only_zero":
            int(metrics[8] or 0) == 0,
        "complete_economics_valid":
            int(metrics[9] or 0) == 0,
        "engine_exact_same_layer_classification_exact":
            int(metrics[10] or 0) == 0
            and int(
                classification_counts.get(
                    "exact_same_layer_common",
                    0,
                )
            )
            == EXPECTED_CANDIDATES,
        "exact_date_quote_coverage_complete":
            int(metrics[11] or 0) == 0,
        "outcome_candidate_type_counts_exact":
            int(metrics[12])
            == EXPECTED_CURRENT_CONTROLS
            and int(metrics[13])
            == EXPECTED_ALTERNATIVES,
        "bridge_required_leg_rows_selected":
            int(bridge_counts["selected_quote_row_count"])
            == int(bridge_counts["required_structure_leg_count"]),
        "bridge_structure_count_exact":
            int(bridge_counts["selected_structure_count"])
            == EXPECTED_CANDIDATES,
        "bridge_structure_leg_rows_unique":
            int(bridge_counts["selected_quote_row_count"])
            == int(bridge_counts["selected_structure_leg_count"])
            and int(
                bridge_counts[
                    "selected_structure_leg_duplicate_count"
                ]
            )
            == 0,
        "bridge_common_layer_structure_count_exact":
            int(bridge_counts["common_layer_structure_count"])
            == EXPECTED_COMMON_LAYER_BRIDGE,
        "bridge_locked_cross_layer_structure_count_exact":
            int(
                bridge_counts[
                    "locked_cross_layer_structure_count"
                ]
            )
            == EXPECTED_SAME_CROSS_LAYER,
        "bridge_fallback_cross_layer_structure_count_exact":
            int(
                bridge_counts[
                    "fallback_cross_layer_structure_count"
                ]
            )
            == EXPECTED_FALLBACK_CROSS_LAYER_BRIDGE,
        "bridge_provenance_modes_reconcile":
            int(bridge_counts["common_layer_structure_count"])
            + int(
                bridge_counts[
                    "locked_cross_layer_structure_count"
                ]
            )
            + int(
                bridge_counts[
                    "fallback_cross_layer_structure_count"
                ]
            )
            == EXPECTED_CANDIDATES,
        "bridge_cross_layer_really_uses_multiple_layers":
            int(
                bridge_counts[
                    "cross_layer_single_layer_violation_count"
                ]
            )
            == 0,
        "bridge_price_conflict_zero":
            int(bridge_counts["price_conflict_row_count"])
            == 0
            and int(
                bridge_counts[
                    "same_layer_duplicate_price_conflict_count"
                ]
            )
            == 0,
        "bridge_synthetic_quotes_present":
            int(bridge_counts["synthetic_quote_count"]) > 0,
        "post_projection_bridge_structure_count_exact":
            int(
                parity_probe_counts[
                    "exact_bridge_structure_count"
                ]
            )
            == EXPECTED_POST_PROJECTION_PARITY_STRUCTURES,
        "post_projection_bridge_structure_leg_count_exact":
            int(
                parity_probe_counts[
                    "exact_bridge_structure_leg_count"
                ]
            )
            == EXPECTED_POST_PROJECTION_PARITY_STRUCTURE_LEGS,
        "post_projection_bridge_quote_rows_present":
            int(
                parity_probe_counts[
                    "exact_bridge_quote_row_count"
                ]
            )
            >= EXPECTED_POST_PROJECTION_PARITY_STRUCTURE_LEGS,
        "post_projection_bridge_geometry_counts_exact":
            int(
                parity_probe_counts[
                    "same_expiration_exact_structure_count"
                ]
            )
            == EXPECTED_SAME_EXPIRATION
            and int(
                parity_probe_counts[
                    "multi_expiration_exact_structure_count"
                ]
            )
            == EXPECTED_MULTI_EXPIRATION,
        "engine_missing_exact_quote_count_zero":
            int(
                classification_counts.get(
                    "exact_date_missing_one_or_more_legs",
                    0,
                )
            )
            == 0,
        "engine_secondary_synthetic_price_conflict_zero":
            int(
                synthetic_counts.get(
                    "price_conflict_row_count",
                    0,
                )
            )
            == 0,
        "quote_lineage_structure_count_exact":
            int(lineage_metrics[1])
            == EXPECTED_CANDIDATES,
        "quote_lineage_structure_leg_unique":
            int(lineage_metrics[0])
            == int(lineage_metrics[2]),
        "quote_lineage_dates_complete":
            int(lineage_metrics[3] or 0) == 0,
        "quote_lineage_quotes_valid":
            int(lineage_metrics[4] or 0) == 0,
        "quote_lineage_cross_layer_count_exact":
            int(lineage_metrics[5])
            == (
                EXPECTED_SAME_CROSS_LAYER
                + EXPECTED_FALLBACK_CROSS_LAYER_BRIDGE
            ),
        "quote_lineage_common_layer_count_exact":
            int(lineage_metrics[6])
            == EXPECTED_COMMON_LAYER_BRIDGE,
        "original_control_baseline_rows_exact":
            int(baseline_stats.get("row_count") or 0)
            == EXPECTED_ORIGINAL_CONTROL_BASELINE,
        "original_control_parity_exact":
            original_control_mismatch_count == 0,
        "original_control_baseline_overlap_exact":
            baseline_overlap_count
            == EXPECTED_ORIGINAL_CONTROL_BASELINE,
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "portfolio_replay_not_performed": True,
        "promotion_not_performed": True,
    }
    blockers = [
        name
        for name, passed in checks.items()
        if not passed
    ]

    noncomplete_count = (
        EXPECTED_CANDIDATES - complete_count
    )
    projected_complete_winners = (
        CURRENT_COMPLETE_WINNERS + complete_count
    )
    projected_remaining_noncomplete = (
        CURRENT_NONCOMPLETE_WINNERS - complete_count
    )

    warnings: list[str] = []
    if noncomplete_count:
        warnings.append(
            f"{noncomplete_count} of the 194 locked candidates "
            "remain noncomplete because of entry, execution-price, "
            "or risk-capital states. They must remain explicit "
            "noncomplete decisions in any merge."
        )
    warnings.append(
        "The economic results validate the previously locked "
        "outcome-blind lifecycle rules. They are not authorized "
        "as an objective for changing the lock."
    )
    if projected_complete_winners < TOTAL_SELECTED_WINNERS:
        warnings.append(
            "Even after merging complete recovered outcomes, the "
            "selected decision stream remains incomplete. Portfolio "
            "performance must continue to report observed coverage."
        )

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_noncomplete_locked_"
        "recovery_economic_preflight_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_noncomplete_locked_recovery_"
            "economic_preflight_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checks": checks,
        "inputs": {
            "lock_summary_path":
                str(inputs["lock_summary_path"]),
            "lock_summary_sha256":
                sha256(inputs["lock_summary_path"]),
            "lock_source_path":
                str(inputs["lock_source"]),
            "lock_source_sha256":
                sha256(inputs["lock_source"]),
            "boundary_summary_path":
                str(inputs["boundary_summary_path"]),
            "boundary_summary_sha256":
                sha256(inputs["boundary_summary_path"]),
            "boundary_source_path":
                str(inputs["boundary_source"]),
            "boundary_source_sha256":
                sha256(inputs["boundary_source"]),
            "failed_v109_summary_path":
                str(inputs["failed_v109_summary_path"]),
            "failed_v109_summary_sha256":
                sha256(inputs["failed_v109_summary_path"]),
            "parity_source_path":
                str(inputs["parity_source"]),
            "parity_source_sha256":
                sha256(inputs["parity_source"]),
            "exact_date_engine_path":
                str(inputs["engine_source"]),
            "exact_date_engine_sha256":
                sha256(inputs["engine_source"]),
            "locked_candidate_path":
                str(inputs["candidate_path"]),
            "locked_candidate_sha256":
                sha256(inputs["candidate_path"]),
            "structure_summary_path":
                str(inputs["structure_summary_path"]),
            "structure_cache_root":
                str(inputs["structure_cache_root"]),
            "continuity_summary_path":
                str(inputs["continuity_summary_path"]),
            "quotes_valid_path":
                str(inputs["quotes_valid_path"]),
            "quotes_valid_sha256":
                sha256(inputs["quotes_valid_path"]),
            "clean_rebuild_summary_path":
                str(inputs["rebuild_summary_path"]),
            "baseline_path":
                str(inputs["baseline_path"]),
            "baseline_sha256":
                sha256(inputs["baseline_path"]),
        },
        "policy_contract": {
            "locked_policy_id": LOCKED_POLICY_ID,
            "coordinated_close_label_policy_id":
                LOCKED_POLICY_ID,
            "native_economic_policy_id":
                ECONOMIC_POLICY_ID,
            "native_economic_policy_source":
                "all_structure_bulk_outcome_parity_preflight.POLICY_ID",
            "coordinated_and_economic_policy_ids_are_distinct":
                clean(LOCKED_POLICY_ID) != clean(ECONOMIC_POLICY_ID),
            "same_expiration_policy_id":
                "same_f15_x1_p05_s2000",
            "multi_expiration_policy_id":
                "multi_f15_p10_s4000",
            "cross_layer_provenance_policy_id":
                CROSS_LAYER_POLICY_ID,
            "candidate_count": EXPECTED_CANDIDATES,
            "realized_profitability_used_to_select_policy":
                False,
            "historical_probability_used_to_select_policy":
                False,
            "candidate_type_used_to_select_policy": False,
            "economic_results_may_change_policy": False,
            "prescribed_target_projection": {
                "target_exit_date_replaced_with_selected_close_date":
                    True,
                "holding_period_recomputed_from_selected_close_date":
                    True,
                "source_target_retained_in_locked_candidate_columns":
                    True,
            },
            "predecessor_probe_evidence": {
                "same_expiration_structures_before_engine_projection":
                    EXPECTED_INITIAL_PARITY_STRUCTURES,
                "same_expiration_structure_leg_rows_before_engine_projection":
                    EXPECTED_INITIAL_PARITY_STRUCTURE_LEGS,
                "multi_expiration_contract_only_before_engine_projection":
                    EXPECTED_INITIAL_PARITY_CONTRACT_ONLY,
            },
            "post_projection_bridge_contract": {
                "bridge_install_boundary":
                    "build_scope_callback_after_engine_source_projection",
                "expected_structure_count":
                    EXPECTED_POST_PROJECTION_PARITY_STRUCTURES,
                "expected_structure_leg_count":
                    EXPECTED_POST_PROJECTION_PARITY_STRUCTURE_LEGS,
                "native_engine_source_changed": False,
            },
            "exact_date_quote_bridge": {
                "layer_id": BRIDGE_LAYER_ID,
                "layer_type": BRIDGE_LAYER_TYPE,
                "source_path": BRIDGE_SOURCE_PATH,
                "common_layer_preferred_for_non_cross_layer_candidates":
                    True,
                "deterministic_per_leg_layer_priority_for_cross_layer":
                    True,
                "original_quote_lineage_preserved": True,
            },
        },
        "metrics": {
            "locked_candidate_count":
                EXPECTED_CANDIDATES,
            "complete_recovered_outcome_count":
                complete_count,
            "noncomplete_recovered_outcome_count":
                noncomplete_count,
            "complete_recovery_fraction":
                complete_count / EXPECTED_CANDIDATES,
            "state_counts": state_counts,
            "same_expiration_candidate_count":
                EXPECTED_SAME_EXPIRATION,
            "multi_expiration_candidate_count":
                EXPECTED_MULTI_EXPIRATION,
            "exact_same_layer_count":
                int(
                    classification_counts.get(
                        "exact_same_layer_common",
                        0,
                    )
                ),
            "exact_cross_layer_count":
                int(
                    classification_counts.get(
                        "exact_cross_layer_only",
                        0,
                    )
                ),
            "prescribed_target_projection_counts":
                target_projection_counts,
            "direct_bridge_counts":
                bridge_counts,
            "parity_quote_scope_probe_counts":
                parity_probe_counts,
            "quote_lineage_row_count":
                int(lineage_metrics[0]),
            "quote_lineage_structure_count":
                int(lineage_metrics[1]),
            "quote_lineage_cross_layer_structure_count":
                int(lineage_metrics[5]),
            "quote_lineage_common_layer_structure_count":
                int(lineage_metrics[6]),
            "invalid_complete_economics_count":
                int(metrics[9] or 0),
            "selected_date_mismatch_count":
                int(metrics[4] or 0),
            "missing_common_date_count":
                int(metrics[7] or 0),
            "contract_only_count":
                int(metrics[8] or 0),
            "original_control_mismatch_count":
                original_control_mismatch_count,
            "original_control_mismatch_reason_counts":
                mismatch_reason_counts,
            "baseline_overlap_count":
                baseline_overlap_count,
            "projected_complete_selected_winner_count":
                projected_complete_winners,
            "projected_complete_selected_winner_fraction":
                projected_complete_winners
                / TOTAL_SELECTED_WINNERS,
            "projected_remaining_noncomplete_winner_count":
                projected_remaining_noncomplete,
        },
        "engine_evidence": {
            "engine_contract":
                clean(engine_result.get("engine_contract")),
            "classification_counts":
                classification_counts,
            "synthetic_counts":
                synthetic_counts,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "locked_recovery_outcomes_path":
                str(outcome_path),
            "locked_recovery_outcomes_sha256":
                sha256(outcome_path),
            "locked_recovery_outcomes_bytes":
                outcome_path.stat().st_size,
            "quote_lineage_path":
                str(lineage_path),
            "quote_lineage_sha256":
                sha256(lineage_path),
            "quote_lineage_bytes":
                lineage_path.stat().st_size,
        },
        "paths": {
            **{
                name: str(path)
                for name, path in paths.items()
            },
            "summary": str(summary_path),
        },
        "assessment": {
            "economic_preflight_complete": not blockers,
            "complete_recovered_outcome_merge_authorized":
                not blockers and complete_count > 0,
            "noncomplete_recovered_rows_must_remain_censored":
                True,
            "portfolio_replay_authorized": False,
            "complete_decision_stream_portfolio_claim_authorized":
                False,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The exact 194 outcome-blind locked recovery candidates passed a "
                "post-projection parity quote-bridge probe and "
                "candidates were evaluated with the validated native "
                "exact-date engine. A passing result authorizes a "
                "shadow merge of complete recovered outcomes only. "
                "Any remaining noncomplete candidates stay explicit "
                "and no full-stream performance claim is authorized."
            ),
        },
        "recommended_next_action": (
            "merge only the complete locked-recovery outcomes into "
            "a new shadow selected-winner outcome stream. Preserve "
            "all 4,952 existing complete winners exactly, retain "
            "all remaining noncomplete decisions without backfill, "
            "and re-audit coverage before portfolio replay."
            if not blockers and complete_count > 0
            else (
                "no recovered outcomes are mergeable; retain the "
                "current observed-outcome stream."
                if not blockers
                else "resolve economic-preflight blockers before any merge."
            )
        ),
        "canonical_mutation_policy": "none",
        "outcome_merge_performed": False,
        "portfolio_replay_performed": False,
        "expectancy_trained": False,
        "training_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds":
            time.monotonic() - started,
    }
    write_json(summary_path, summary)

    _drop_scope(connection, "locked_final")
    connection.close()

    print("", flush=True)
    print(
        "--- locked recovery economic preflight compact ---",
        flush=True,
    )
    print(
        f"is_ready: {summary['is_ready']}",
        flush=True,
    )
    print(
        f"blocker_count: {summary['blocker_count']}",
        flush=True,
    )
    print(
        f"locked_candidate_count: "
        f"{EXPECTED_CANDIDATES:,}",
        flush=True,
    )
    print(
        f"complete_recovered_outcome_count: "
        f"{complete_count:,}",
        flush=True,
    )
    print(
        f"noncomplete_recovered_outcome_count: "
        f"{noncomplete_count:,}",
        flush=True,
    )
    print(
        "projected_complete_selected_winner_count: "
        f"{projected_complete_winners:,}",
        flush=True,
    )
    print(
        "projected_complete_selected_winner_fraction: "
        f"{projected_complete_winners / TOTAL_SELECTED_WINNERS:.6f}",
        flush=True,
    )
    print(
        "complete_recovered_outcome_merge_authorized: "
        f"{summary['assessment']['complete_recovered_outcome_merge_authorized']}",
        flush=True,
    )
    print(
        "portfolio_replay_authorized: False",
        flush=True,
    )
    print(
        "expectancy_training_authorized: False",
        flush=True,
    )
    print(
        f"recommended_next_action: "
        f"{summary['recommended_next_action']}",
        flush=True,
    )
    return summary
