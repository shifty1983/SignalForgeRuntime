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
    "signalforge_grouped_selected_held_contract_backfill_"
    "shadow_outcome_recompute.v1_0_0"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_held_contract_backfill_"
    "shadow_outcome_recompute"
)

EXPECTED_CONTINUITY_SUMMARY_SHA256 = (
    "1dd106a8634aff627206643a7d68148d403efe9710049e9e8fbe7ec6ce29e313"
)
EXPECTED_STRUCTURE_CONTINUITY_SHA256 = (
    "f12f037de320ecdda1d895583f7642878f94fbe26c2c5b0360324649d767b731"
)
EXPECTED_SELECTED_STRUCTURE_DATES_SHA256 = (
    "8abde0081f03c874ae454ad4630405733175c8efeb8f238f6e64ccea9faa2667"
)
EXPECTED_SELECTED_QUOTE_ROWS_SHA256 = (
    "a4e41c024b1abc60ecf9bf29cfa98e62fd6e219848a6a508854ccd0875ccb34a"
)
EXPECTED_SELECTED_QUOTE_PARQUET_SHA256 = (
    "2023f5cb3bb7ce50203f14d5a890ae1b6b73a2b3b8a80345787e0aaeea40f550"
)
EXPECTED_STRUCTURE_CONTINUITY_PARQUET_SHA256 = (
    "3e6418dbb9bbfec7bd84c82758db36d780e9e58369c2caa4f5d9a068f74793ef"
)
EXPECTED_SELECTED_LEG_SCOPE_SHA256 = (
    "acab98f643e69f3e71143fd37451ce9ce3ef8c5a1bc0c8595fb4083b2f976ded"
)

EXPECTED_PARITY_SOURCE_SHA256 = (
    "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
)
EXPECTED_EXACT_DATE_ENGINE_SHA256 = (
    "e035c05d45d539290613b0ed49501949a6e43bce51ec5d08c274fd90011913d7"
)
EXPECTED_QUOTES_VALID_SHA256 = (
    "8ba896bd4556d713dfdf8e68d070efb416d4c2912b5941b6278b1dce4b141321"
)

EXPECTED_TARGET_STRUCTURES = 1_279
EXPECTED_TARGET_LEGS = 2_915
EXPECTED_PRIMARY_STRUCTURES = 1_277
EXPECTED_EXTENSION_STRUCTURES = 2
EXPECTED_ORIGINAL_SELECTED_QUOTE_ROWS = 1_038
EXPECTED_QUANTCONNECT_SELECTED_QUOTE_ROWS = 1_877
EXPECTED_ORIGINAL_CONTROL_BASELINE = 63_094
TOTAL_SELECTED_WINNERS = 7_150
CURRENT_COMPLETE_WINNERS = 5_146
CURRENT_NONCOMPLETE_WINNERS = 2_004

COORDINATED_POLICY_ID = (
    "held_contract_backfill_shadow_exact_date_v1"
)
ECONOMIC_POLICY_ID = parity.POLICY_ID
REFERENCE_POLICY_ID = (
    "selected_complete_leg_same_date_bridge_v1"
)
BRIDGE_LAYER_ID = "L000_HELD_CONTRACT_BACKFILL_SHADOW"
BRIDGE_LAYER_TYPE = "held_contract_backfill_shadow_exact_date"
BRIDGE_SOURCE_PATH = (
    "synthetic://signalforge/held-contract-backfill-shadow"
)
ROW_TOLERANCE = 1e-9

REFERENCE_SELECTED_REQUIRED_COLUMNS = {
    "structure_id",
    "source_strategy_candidate_id",
    "symbol",
    "decision_date",
    "decision_year",
    "strategy",
    "holding_period_days",
    "is_current_control",
    "close_source",
    "selected_close_date",
    "earliest_expiration",
    "latest_expiration",
    "selected_leg_count",
    "coordinated_close_policy_id",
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


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def relation_columns(
    connection: Any,
    relation_name: str,
) -> set[str]:
    return {
        clean(row[0])
        for row in connection.execute(
            f"DESCRIBE SELECT * FROM {relation_name}"
        ).fetchall()
    }


def drop_scope(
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


def latest_ready_continuity_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_held_contract_backfill_"
        "complete_leg_continuity_audit_summary.json"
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
        if (
            sha256(path) == EXPECTED_CONTINUITY_SUMMARY_SHA256
            and bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and bool(
                (value.get("assessment") or {}).get(
                    "shadow_outcome_recompute_authorized"
                )
            )
            and int(metrics.get("full_common_date_count") or 0)
            == EXPECTED_TARGET_STRUCTURES
            and int(metrics.get("selected_quote_row_count") or 0)
            == EXPECTED_TARGET_LEGS
            and int(
                metrics.get(
                    "primary_window_common_date_count"
                )
                or 0
            )
            == EXPECTED_PRIMARY_STRUCTURES
            and int(
                metrics.get(
                    "extension_window_common_date_count"
                )
                or 0
            )
            == EXPECTED_EXTENSION_STRUCTURES
        ):
            return path, value
    raise FileNotFoundError(
        "No ready pinned held-contract complete-leg continuity "
        "audit summary was found."
    )


def discover_inputs(
    repo_root: Path,
) -> dict[str, Any]:
    continuity_summary_path, continuity_summary = (
        latest_ready_continuity_summary(repo_root)
    )
    paths = continuity_summary.get("paths") or {}
    cache = continuity_summary.get("cache") or {}
    continuity_inputs = continuity_summary.get("inputs") or {}

    selected_leg_scope_path = Path(
        clean(continuity_inputs.get("leg_quote_scope_path"))
    )
    structure_continuity_path = Path(
        clean(paths.get("structure_continuity"))
    )
    selected_structure_dates_path = Path(
        clean(paths.get("selected_structure_dates"))
    )
    selected_quote_rows_path = Path(
        clean(paths.get("selected_quote_rows"))
    )
    selected_quote_parquet_path = Path(
        clean(cache.get("selected_quote_rows_parquet"))
    )
    structure_continuity_parquet_path = Path(
        clean(cache.get("structure_continuity_parquet"))
    )

    verify_file(
        selected_leg_scope_path,
        EXPECTED_SELECTED_LEG_SCOPE_SHA256,
        "pinned selected-leg quote scope",
    )
    verify_file(
        structure_continuity_path,
        EXPECTED_STRUCTURE_CONTINUITY_SHA256,
        "structure continuity output",
    )
    verify_file(
        selected_structure_dates_path,
        EXPECTED_SELECTED_STRUCTURE_DATES_SHA256,
        "selected structure dates output",
    )
    verify_file(
        selected_quote_rows_path,
        EXPECTED_SELECTED_QUOTE_ROWS_SHA256,
        "selected quote rows output",
    )
    verify_file(
        selected_quote_parquet_path,
        EXPECTED_SELECTED_QUOTE_PARQUET_SHA256,
        "selected quote rows cache",
    )
    verify_file(
        structure_continuity_parquet_path,
        EXPECTED_STRUCTURE_CONTINUITY_PARQUET_SHA256,
        "structure continuity cache",
    )

    parity_source = (
        repo_root
        / "src/signalforge/backtesting/"
          "all_structure_bulk_outcome_parity_preflight.py"
    )
    engine_source = (
        repo_root
        / "src/signalforge/engines/outcomes/"
          "multi_expiration_exact_date_coordinated_close.py"
    )
    verify_file(
        parity_source,
        EXPECTED_PARITY_SOURCE_SHA256,
        "bulk outcome parity source",
    )
    verify_file(
        engine_source,
        EXPECTED_EXACT_DATE_ENGINE_SHA256,
        "native exact-date outcome engine",
    )

    structure_summary_path, structure_summary = (
        parity.discover_structure_summary(repo_root)
    )
    continuity_source_summary_path, continuity_source_summary = (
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
            (continuity_source_summary.get("paths") or {}).get(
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
            f"Structure cache is missing: {structure_cache_root}"
        )
    verify_file(
        quotes_valid_path,
        EXPECTED_QUOTES_VALID_SHA256,
        "validated continuity quote warehouse",
    )
    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"Control baseline is missing: {baseline_path}"
        )

    return {
        "continuity_summary_path": continuity_summary_path,
        "continuity_summary": continuity_summary,
        "selected_leg_scope_path":
            selected_leg_scope_path,
        "structure_continuity_path":
            structure_continuity_path,
        "selected_structure_dates_path":
            selected_structure_dates_path,
        "selected_quote_rows_path":
            selected_quote_rows_path,
        "selected_quote_parquet_path":
            selected_quote_parquet_path,
        "structure_continuity_parquet_path":
            structure_continuity_parquet_path,
        "parity_source": parity_source,
        "engine_source": engine_source,
        "structure_summary_path": structure_summary_path,
        "structure_cache_root": structure_cache_root,
        "continuity_source_summary_path":
            continuity_source_summary_path,
        "quotes_valid_path": quotes_valid_path,
        "rebuild_summary_path": rebuild_summary_path,
        "baseline_path": baseline_path,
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
    parity.create_source_views(
        connection,
        structure_cache=inputs["structure_cache_root"],
        quotes_path=inputs["quotes_valid_path"],
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE shadow_source_leg_scope AS
        SELECT trim(structure_id) AS structure_id,
               CAST(leg_index AS INTEGER) AS leg_index,
               upper(
                   replace(
                       trim(option_symbol_norm),
                       ' ',
                       ''
                   )
               ) AS option_symbol_norm,
               TRY_CAST(entry_bid AS DOUBLE) AS entry_bid,
               TRY_CAST(entry_ask AS DOUBLE) AS entry_ask,
               TRY_CAST(entry_mid AS DOUBLE) AS entry_mid
          FROM read_csv_auto(
               {sql_literal(
                   Path(
                       inputs["selected_leg_scope_path"]
                   ).as_posix()
               )},
               header=true,
               all_varchar=true
          )
        """
    )
    source_leg_columns = relation_columns(
        connection,
        "shadow_source_leg_scope",
    )
    required_source_leg_columns = {
        "structure_id",
        "leg_index",
        "option_symbol_norm",
        "entry_bid",
        "entry_ask",
        "entry_mid",
    }
    missing_source_leg_columns = sorted(
        required_source_leg_columns - source_leg_columns
    )
    if missing_source_leg_columns:
        raise ValueError(
            "Pinned selected-leg scope schema changed; "
            f"missing columns={missing_source_leg_columns}"
        )
    source_leg_key_count = connection.execute(
        """
        SELECT COUNT(*)
          FROM (
                SELECT structure_id,leg_index
                  FROM shadow_source_leg_scope
                 GROUP BY 1,2
                HAVING COUNT(*)<>1
               )
        """
    ).fetchone()[0]
    if int(source_leg_key_count or 0) != 0:
        raise ValueError(
            "Pinned selected-leg scope contains duplicate "
            "structure/leg keys."
        )
    return connection


def validate_original_control(
    connection: Any,
    baseline_path: Path,
) -> dict[str, Any]:
    baseline_stats = parity.load_baseline(
        connection,
        baseline_path,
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
    reason_rows = connection.execute(
        """
        SELECT mismatch_reason,COUNT(*)::BIGINT
          FROM control_mismatches
         WHERE mismatch_reason IS NOT NULL
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    reason_counts = {
        clean(reason): int(count)
        for reason, count in reason_rows
    }
    mismatch_count = sum(reason_counts.values())
    overlap_count = int(
        connection.execute(
            """
            SELECT COUNT(*)
              FROM control_mismatches
             WHERE structure_id IS NOT NULL
            """
        ).fetchone()[0]
    )
    drop_scope(connection, "control")

    return {
        "baseline_row_count":
            int(baseline_stats.get("row_count") or 0),
        "baseline_overlap_count": overlap_count,
        "mismatch_count": mismatch_count,
        "mismatch_reason_counts": reason_counts,
    }


def load_shadow_targets(
    connection: Any,
    inputs: Mapping[str, Any],
) -> dict[str, Any]:
    connection.execute(
        f"""
        CREATE TEMP TABLE shadow_target_structures AS
        SELECT *
          FROM read_parquet(
               {sql_literal(
                   Path(
                       inputs[
                           "structure_continuity_parquet_path"
                       ]
                   ).as_posix()
               )}
          )
         WHERE full_common_date_flag
           AND shadow_outcome_recompute_eligible
           AND NOT canonical_outcome_fill_authorized
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE shadow_selected_quote_rows AS
        SELECT *
          FROM read_parquet(
               {sql_literal(
                   Path(
                       inputs[
                           "selected_quote_parquet_path"
                       ]
                   ).as_posix()
               )}
          )
        """
    )

    counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM shadow_target_structures)::BIGINT,
          (
            SELECT COUNT(DISTINCT structure_id)
              FROM shadow_target_structures
          )::BIGINT,
          (
            SELECT COUNT(*)
              FROM shadow_selected_quote_rows
          )::BIGINT,
          (
            SELECT COUNT(DISTINCT structure_id)
              FROM shadow_selected_quote_rows
          )::BIGINT,
          (
            SELECT COUNT(DISTINCT (
                structure_id,
                leg_index
            ))
              FROM shadow_selected_quote_rows
          )::BIGINT,
          (
            SELECT COUNT(*)
              FROM (
                SELECT structure_id,leg_index
                  FROM shadow_selected_quote_rows
                 GROUP BY 1,2
                HAVING COUNT(*)<>1
              )
          )::BIGINT,
          (
            SELECT SUM(
                CASE
                  WHEN selected_window_class='primary_window'
                  THEN 1 ELSE 0
                END
            )
              FROM shadow_target_structures
          )::BIGINT,
          (
            SELECT SUM(
                CASE
                  WHEN selected_window_class='extension_window'
                  THEN 1 ELSE 0
                END
            )
              FROM shadow_target_structures
          )::BIGINT,
          (
            SELECT SUM(
                CASE
                  WHEN source_kind='original_continuity'
                  THEN 1 ELSE 0
                END
            )
              FROM shadow_selected_quote_rows
          )::BIGINT,
          (
            SELECT SUM(
                CASE
                  WHEN source_kind='quantconnect_backfill'
                  THEN 1 ELSE 0
                END
            )
              FROM shadow_selected_quote_rows
          )::BIGINT
        """
    ).fetchone()

    result = {
        "target_structure_count": int(counts[0] or 0),
        "target_structure_id_count": int(counts[1] or 0),
        "selected_quote_row_count": int(counts[2] or 0),
        "selected_quote_structure_count": int(counts[3] or 0),
        "selected_structure_leg_count": int(counts[4] or 0),
        "selected_structure_leg_duplicate_count":
            int(counts[5] or 0),
        "primary_window_structure_count":
            int(counts[6] or 0),
        "extension_window_structure_count":
            int(counts[7] or 0),
        "original_selected_quote_row_count":
            int(counts[8] or 0),
        "quantconnect_selected_quote_row_count":
            int(counts[9] or 0),
    }

    expected = {
        "target_structure_count": EXPECTED_TARGET_STRUCTURES,
        "target_structure_id_count": EXPECTED_TARGET_STRUCTURES,
        "selected_quote_row_count": EXPECTED_TARGET_LEGS,
        "selected_quote_structure_count":
            EXPECTED_TARGET_STRUCTURES,
        "selected_structure_leg_count": EXPECTED_TARGET_LEGS,
        "selected_structure_leg_duplicate_count": 0,
        "primary_window_structure_count":
            EXPECTED_PRIMARY_STRUCTURES,
        "extension_window_structure_count":
            EXPECTED_EXTENSION_STRUCTURES,
        "original_selected_quote_row_count":
            EXPECTED_ORIGINAL_SELECTED_QUOTE_ROWS,
        "quantconnect_selected_quote_row_count":
            EXPECTED_QUANTCONNECT_SELECTED_QUOTE_ROWS,
    }
    if result != expected:
        raise ValueError(
            "Shadow target scope changed: "
            + json.dumps(result, sort_keys=True)
        )

    return result


def validate_selected_quote_contract(
    connection: Any,
) -> dict[str, int]:
    connection.execute(
        """
        CREATE TEMP TABLE shadow_selected_quote_validation AS
        SELECT q.structure_id,
               q.leg_index,
               q.option_symbol_norm,
               q.selected_close_date,
               q.entry_bid AS selected_entry_bid,
               q.entry_ask AS selected_entry_ask,
               q.entry_mid AS selected_entry_mid,
               q.exit_bid,
               q.exit_ask,
               q.exit_mid,
               l.option_symbol_norm AS source_option_symbol_norm,
               l.entry_bid AS source_entry_bid,
               l.entry_ask AS source_entry_ask,
               l.entry_mid AS source_entry_mid,
               CASE
                 WHEN COALESCE(l.option_symbol_norm,'')
                      =q.option_symbol_norm
                 THEN 0 ELSE 1
               END AS option_identity_mismatch,
               CASE
                 WHEN l.entry_bid IS NOT NULL
                      AND l.entry_ask IS NOT NULL
                      AND l.entry_mid IS NOT NULL
                      AND ABS(l.entry_bid-q.entry_bid)<=1e-9
                      AND ABS(l.entry_ask-q.entry_ask)<=1e-9
                      AND ABS(l.entry_mid-q.entry_mid)<=1e-9
                 THEN 0 ELSE 1
               END AS entry_price_mismatch,
               CASE
                 WHEN q.exit_bid IS NULL
                      OR q.exit_ask IS NULL
                      OR q.exit_mid IS NULL
                      OR NOT isfinite(q.exit_bid)
                      OR NOT isfinite(q.exit_ask)
                      OR NOT isfinite(q.exit_mid)
                      OR q.exit_bid<0
                      OR q.exit_ask<q.exit_bid
                      OR q.exit_mid<q.exit_bid-1e-9
                      OR q.exit_mid>q.exit_ask+1e-9
                 THEN 1 ELSE 0
               END AS invalid_exit_quote
          FROM shadow_selected_quote_rows q
          LEFT JOIN shadow_source_leg_scope l
            ON l.structure_id=q.structure_id
           AND l.leg_index=q.leg_index
        """
    )
    row = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               SUM(
                   CASE WHEN source_option_symbol_norm IS NULL
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(option_identity_mismatch)::BIGINT,
               SUM(entry_price_mismatch)::BIGINT,
               SUM(invalid_exit_quote)::BIGINT
          FROM shadow_selected_quote_validation
        """
    ).fetchone()
    result = {
        "validated_quote_row_count": int(row[0] or 0),
        "missing_source_leg_count": int(row[1] or 0),
        "option_identity_mismatch_count": int(row[2] or 0),
        "entry_price_mismatch_count": int(row[3] or 0),
        "invalid_exit_quote_count": int(row[4] or 0),
    }
    if result != {
        "validated_quote_row_count": EXPECTED_TARGET_LEGS,
        "missing_source_leg_count": 0,
        "option_identity_mismatch_count": 0,
        "entry_price_mismatch_count": 0,
        "invalid_exit_quote_count": 0,
    }:
        raise ValueError(
            "Selected quote contract failed: "
            + json.dumps(result, sort_keys=True)
        )
    return result


def activate_shadow_target_projection(
    connection: Any,
) -> dict[str, Any]:
    structure_columns = relation_columns(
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
            "Structure source cannot support target projection; "
            f"missing columns={missing}"
        )

    connection.execute(
        """
        CREATE TEMP TABLE shadow_pre_projection_structures AS
        SELECT *
          FROM structures_all
        """
    )

    replacements = [
        """
        CAST(
            DATE_DIFF(
                'day',
                CAST(s.decision_date AS DATE),
                CAST(t.selected_close_date AS DATE)
            )
            AS INTEGER
        ) AS holding_period_days
        """.strip(),
    ]
    appended: list[str] = []

    target_sql = (
        "CAST(t.selected_close_date AS DATE) AS target_exit_date"
    )
    if "target_exit_date" in structure_columns:
        replacements.append(target_sql)
    else:
        appended.append(target_sql)

    if "scheduled_target_exit_date" in structure_columns:
        replacements.append(
            "CAST(t.selected_close_date AS DATE) "
            "AS scheduled_target_exit_date"
        )

    replacement_sql = ",\n                   ".join(
        replacements
    )
    append_sql = (
        ",\n               " + ",\n               ".join(appended)
        if appended
        else ""
    )

    connection.execute(
        f"""
        CREATE TEMP TABLE shadow_projected_structures AS
        SELECT s.* REPLACE(
                   {replacement_sql}
               ){append_sql}
          FROM shadow_pre_projection_structures s
          JOIN shadow_target_structures t USING (structure_id)
        """
    )
    exact_date_engine.drop_relation_if_exists(
        connection,
        "structures_all",
    )
    connection.execute(
        """
        CREATE TEMP VIEW structures_all AS
        SELECT * FROM shadow_projected_structures
        """
    )

    row = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT s.structure_id)::BIGINT,
               SUM(
                   CASE
                     WHEN CAST(s.target_exit_date AS DATE)
                          <>CAST(t.selected_close_date AS DATE)
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN CAST(s.holding_period_days AS INTEGER)
                          <>CAST(
                               DATE_DIFF(
                                   'day',
                                   CAST(s.decision_date AS DATE),
                                   CAST(t.selected_close_date AS DATE)
                               )
                               AS INTEGER
                            )
                     THEN 1 ELSE 0
                   END
               )::BIGINT
          FROM shadow_projected_structures s
          JOIN shadow_target_structures t USING (structure_id)
        """
    ).fetchone()

    return {
        "projected_structure_count": int(row[0] or 0),
        "projected_structure_id_count": int(row[1] or 0),
        "target_exit_date_mismatch_count": int(row[2] or 0),
        "holding_period_mismatch_count": int(row[3] or 0),
        "target_exit_date_added":
            "target_exit_date" not in structure_columns,
        "scheduled_target_exit_date_replaced":
            "scheduled_target_exit_date" in structure_columns,
    }


def create_reference_selected(
    connection: Any,
) -> dict[str, Any]:
    """Create the exact policy relation required by the native engine."""
    source_columns = relation_columns(
        connection,
        "shadow_pre_projection_structures",
    )

    is_current_control_sql = (
        "COALESCE(TRY_CAST(s.is_current_control AS BOOLEAN),FALSE)"
        if "is_current_control" in source_columns
        else "FALSE"
    )
    close_source_sql = (
        "COALESCE("
        "NULLIF(trim(CAST(s.close_source AS VARCHAR)),''),"
        f"{sql_literal('held_contract_backfill_shadow')}"
        ")"
        if "close_source" in source_columns
        else sql_literal("held_contract_backfill_shadow")
    )
    latest_expiration_sql = (
        "COALESCE("
        "TRY_CAST(s.latest_expiration AS DATE),"
        "CAST(t.earliest_expiration AS DATE)"
        ")"
        if "latest_expiration" in source_columns
        else "CAST(t.earliest_expiration AS DATE)"
    )

    exact_date_engine.drop_relation_if_exists(
        connection,
        "reference_selected",
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE reference_selected AS
        SELECT t.structure_id,
               t.source_strategy_candidate_id,
               t.symbol,
               CAST(t.decision_date AS DATE) AS decision_date,
               EXTRACT(
                   year
                   FROM CAST(t.decision_date AS DATE)
               )::INTEGER AS decision_year,
               t.strategy,
               CAST(
                   DATE_DIFF(
                       'day',
                       CAST(t.decision_date AS DATE),
                       CAST(t.selected_close_date AS DATE)
                   )
                   AS INTEGER
               ) AS holding_period_days,
               {is_current_control_sql} AS is_current_control,
               {close_source_sql} AS close_source,
               CAST(t.selected_close_date AS DATE)
                   AS selected_close_date,
               CAST(t.earliest_expiration AS DATE)
                   AS earliest_expiration,
               {latest_expiration_sql} AS latest_expiration,
               CAST(t.selected_leg_count AS INTEGER)
                   AS selected_leg_count,
               {sql_literal(COORDINATED_POLICY_ID)}
                   AS coordinated_close_policy_id
          FROM shadow_target_structures t
          LEFT JOIN shadow_pre_projection_structures s
            USING (structure_id)
        """
    )

    actual_columns = relation_columns(
        connection,
        "reference_selected",
    )
    missing_columns = sorted(
        REFERENCE_SELECTED_REQUIRED_COLUMNS
        - actual_columns
    )
    if missing_columns:
        raise ValueError(
            "Native engine reference_selected contract is "
            f"incomplete; missing columns={missing_columns}"
        )

    row = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(
                   CASE
                     WHEN source_strategy_candidate_id IS NULL
                       OR trim(source_strategy_candidate_id)=''
                       OR symbol IS NULL
                       OR trim(symbol)=''
                       OR decision_date IS NULL
                       OR strategy IS NULL
                       OR trim(strategy)=''
                       OR selected_close_date IS NULL
                       OR earliest_expiration IS NULL
                       OR latest_expiration IS NULL
                       OR selected_leg_count IS NULL
                       OR selected_leg_count<=0
                       OR coordinated_close_policy_id
                          <>{sql_literal(COORDINATED_POLICY_ID)}
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN selected_close_date<=decision_date
                       OR selected_close_date>earliest_expiration
                       OR latest_expiration<earliest_expiration
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN holding_period_days<>CAST(
                         DATE_DIFF(
                             'day',
                             decision_date,
                             selected_close_date
                         )
                         AS INTEGER
                     )
                     THEN 1 ELSE 0
                   END
               )::BIGINT,
               SUM(
                   CASE
                     WHEN selected_leg_count<>q.quote_leg_count
                     THEN 1 ELSE 0
                   END
               )::BIGINT
          FROM reference_selected r
          LEFT JOIN (
              SELECT structure_id,
                     COUNT(DISTINCT leg_index)::INTEGER
                         AS quote_leg_count
                FROM shadow_selected_quote_rows
               GROUP BY 1
          ) q USING (structure_id)
        """
    ).fetchone()

    result = {
        "reference_row_count": int(row[0] or 0),
        "reference_structure_count": int(row[1] or 0),
        "invalid_required_value_count": int(row[2] or 0),
        "invalid_date_geometry_count": int(row[3] or 0),
        "holding_period_mismatch_count": int(row[4] or 0),
        "selected_leg_count_mismatch_count": int(row[5] or 0),
        "source_is_current_control_preserved":
            "is_current_control" in source_columns,
        "source_close_source_preserved":
            "close_source" in source_columns,
        "source_latest_expiration_preserved":
            "latest_expiration" in source_columns,
    }

    expected_zero = (
        result["invalid_required_value_count"]
        + result["invalid_date_geometry_count"]
        + result["holding_period_mismatch_count"]
        + result["selected_leg_count_mismatch_count"]
    )
    if (
        result["reference_row_count"]
        != EXPECTED_TARGET_STRUCTURES
        or result["reference_structure_count"]
        != EXPECTED_TARGET_STRUCTURES
        or expected_zero != 0
    ):
        raise ValueError(
            "Native engine reference_selected validation failed: "
            + json.dumps(result, sort_keys=True)
        )

    return result


def install_selected_quote_bridge(
    connection: Any,
) -> dict[str, Any]:
    quote_relation = exact_date_engine.resolve_quote_relation(
        connection
    )

    connection.execute(
        """
        CREATE TEMP TABLE shadow_quote_identity_ranked AS
        SELECT option_symbol_norm,
               CAST(selected_close_date AS DATE) AS quote_date,
               exit_bid,
               exit_ask,
               exit_mid,
               COUNT(*) OVER (
                   PARTITION BY
                     option_symbol_norm,
                     CAST(selected_close_date AS DATE)
               )::INTEGER AS request_row_count,
               COUNT(
                   DISTINCT
                   COALESCE(CAST(exit_bid AS VARCHAR),'NULL')
                   ||'|'||
                   COALESCE(CAST(exit_ask AS VARCHAR),'NULL')
                   ||'|'||
                   COALESCE(CAST(exit_mid AS VARCHAR),'NULL')
               ) OVER (
                   PARTITION BY
                     option_symbol_norm,
                     CAST(selected_close_date AS DATE)
               )::INTEGER AS distinct_price_tuple_count,
               ROW_NUMBER() OVER (
                   PARTITION BY
                     option_symbol_norm,
                     CAST(selected_close_date AS DATE)
                   ORDER BY
                     source_priority,
                     numeric_layer_rank,
                     layer_id,
                     source_path,
                     exit_bid,
                     exit_ask,
                     exit_mid
               ) AS identity_row_number
          FROM shadow_selected_quote_rows
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE shadow_quote_identity AS
        SELECT option_symbol_norm,
               quote_date,
               exit_bid,
               exit_ask,
               exit_mid,
               request_row_count,
               distinct_price_tuple_count
          FROM shadow_quote_identity_ranked
         WHERE identity_row_number=1
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE shadow_bridge_synthetic_quotes AS
        SELECT
          {sql_literal(BRIDGE_LAYER_ID)} AS layer_id,
          {sql_literal(BRIDGE_LAYER_TYPE)} AS layer_type,
          {sql_literal(BRIDGE_SOURCE_PATH)} AS source_path,
          option_symbol_norm,
          quote_date,
          exit_bid AS bid,
          exit_ask AS ask,
          exit_mid AS mid
        FROM shadow_quote_identity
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
    relation_rows = connection.execute(
        """
        SELECT table_name,
               list(column_name ORDER BY ordinal_position)
          FROM information_schema.columns
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()

    available_quote_relations: list[str] = []
    for relation_name_raw, columns_raw in relation_rows:
        relation_name = clean(relation_name_raw)
        columns = {
            clean(value)
            for value in (columns_raw or [])
        }
        if (
            quote_contract_columns.issubset(columns)
            and not relation_name.startswith("shadow_")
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
            "shadow_bridge_original_" + relation_name
        )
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
            SELECT * FROM shadow_bridge_synthetic_quotes
            """
        )
        bridged_relations.append(relation_name)

    row = connection.execute(
        """
        SELECT
          (SELECT COUNT(*)
             FROM shadow_selected_quote_rows)::BIGINT,
          (SELECT COUNT(DISTINCT (
                      structure_id,
                      leg_index
                  ))
             FROM shadow_selected_quote_rows)::BIGINT,
          (SELECT COUNT(*)
             FROM shadow_quote_identity)::BIGINT,
          (SELECT COUNT(*)
             FROM shadow_quote_identity
            WHERE distinct_price_tuple_count<>1)::BIGINT,
          (SELECT COUNT(*)
             FROM shadow_bridge_synthetic_quotes)::BIGINT
        """
    ).fetchone()

    return {
        "selected_quote_row_count": int(row[0] or 0),
        "selected_structure_leg_count": int(row[1] or 0),
        "unique_contract_date_identity_count":
            int(row[2] or 0),
        "price_conflict_identity_count": int(row[3] or 0),
        "synthetic_quote_count": int(row[4] or 0),
        "active_quote_relation": quote_relation,
        "bridged_quote_relations": bridged_relations,
    }


def probe_scope_bridge(
    connection: Any,
    prefix: str,
) -> dict[str, int]:
    row = connection.execute(
        f"""
        SELECT
          (
            SELECT COUNT(*)::BIGINT
              FROM {prefix}_leg_quotes q
              JOIN shadow_target_structures t USING (structure_id)
             WHERE q.quote_date=t.selected_close_date
               AND q.layer_id={sql_literal(BRIDGE_LAYER_ID)}
          ),
          (
            SELECT COUNT(DISTINCT q.structure_id)::BIGINT
              FROM {prefix}_leg_quotes q
              JOIN shadow_target_structures t USING (structure_id)
             WHERE q.quote_date=t.selected_close_date
               AND q.layer_id={sql_literal(BRIDGE_LAYER_ID)}
          ),
          (
            SELECT COUNT(DISTINCT (
                       q.structure_id,
                       q.leg_index
                   ))::BIGINT
              FROM {prefix}_leg_quotes q
              JOIN shadow_target_structures t USING (structure_id)
             WHERE q.quote_date=t.selected_close_date
               AND q.layer_id={sql_literal(BRIDGE_LAYER_ID)}
          ),
          (
            SELECT COUNT(*)::BIGINT
              FROM {prefix}_planning_outcomes
             WHERE selected_exit_date IS NULL
          ),
          (
            SELECT COUNT(*)::BIGINT
              FROM {prefix}_planning_outcomes
             WHERE data_state='multi_expiration_contract_only'
          )
        """
    ).fetchone()
    return {
        "exact_bridge_quote_row_count": int(row[0] or 0),
        "exact_bridge_structure_count": int(row[1] or 0),
        "exact_bridge_structure_leg_count": int(row[2] or 0),
        "missing_selected_exit_planning_count":
            int(row[3] or 0),
        "contract_only_planning_count": int(row[4] or 0),
    }


def run_shadow_recompute(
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

    if (
        clean(ECONOMIC_POLICY_ID) != clean(parity.POLICY_ID)
        or clean(ECONOMIC_POLICY_ID)
            == clean(COORDINATED_POLICY_ID)
    ):
        raise RuntimeError(
            "Invalid policy separation for native economics."
        )

    cache_key = hashlib.sha256(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "continuity_summary_sha256":
                    sha256(inputs["continuity_summary_path"]),
                "selected_leg_scope_sha256":
                    sha256(inputs["selected_leg_scope_path"]),
                "selected_quote_parquet_sha256":
                    sha256(
                        inputs["selected_quote_parquet_path"]
                    ),
                "structure_continuity_parquet_sha256":
                    sha256(
                        inputs[
                            "structure_continuity_parquet_path"
                        ]
                    ),
                "parity_source_sha256":
                    sha256(inputs["parity_source"]),
                "engine_source_sha256":
                    sha256(inputs["engine_source"]),
                "quotes_valid_sha256":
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
        / "grouped_selected_held_contract_backfill_"
          "shadow_outcome_recompute_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print("[control] validating original outcomes", flush=True)
    control = validate_original_control(
        connection,
        inputs["baseline_path"],
    )

    print("[scope] loading continuity-selected targets", flush=True)
    target_scope = load_shadow_targets(
        connection,
        inputs,
    )
    selected_quote_contract = validate_selected_quote_contract(
        connection
    )
    projection = activate_shadow_target_projection(
        connection
    )
    reference_selected = create_reference_selected(
        connection
    )

    bridge_state: dict[str, Any] = {
        "scope_call_count": 0,
    }

    def build_scope_with_bridge(
        callback_connection: Any,
        *,
        prefix: str,
        structure_filter_sql: str,
    ) -> None:
        call_count = int(
            bridge_state.get("scope_call_count") or 0
        )
        if call_count == 0:
            bridge_state["bridge"] = (
                install_selected_quote_bridge(
                    callback_connection
                )
            )
        parity.build_scope_tables(
            callback_connection,
            prefix=prefix,
            structure_filter_sql=structure_filter_sql,
        )
        if call_count == 0:
            bridge_state["probe"] = probe_scope_bridge(
                callback_connection,
                prefix,
            )
        bridge_state["scope_call_count"] = call_count + 1

    print("[outcomes] running native exact-date engine", flush=True)
    engine_result = exact_date_engine.build_native_scope(
        connection,
        build_scope_tables=build_scope_with_bridge,
        drop_scope=drop_scope,
        coordinated_policy_id=COORDINATED_POLICY_ID,
        economic_policy_id=ECONOMIC_POLICY_ID,
        reference_policy_id=REFERENCE_POLICY_ID,
        synthetic_layer_id=BRIDGE_LAYER_ID,
        synthetic_layer_type=BRIDGE_LAYER_TYPE,
        synthetic_source_path=BRIDGE_SOURCE_PATH,
        initial_prefix="held_backfill_initial",
        final_prefix="held_backfill_final",
    )

    if int(bridge_state.get("scope_call_count") or 0) != 2:
        raise RuntimeError(
            "Native exact-date engine did not invoke the "
            "scope callback exactly twice."
        )

    connection.execute(
        f"""
        CREATE TEMP TABLE shadow_recomputed_outcomes AS
        SELECT n.*,
               t.selected_close_date
                   AS held_backfill_selected_close_date,
               t.selected_window_class
                   AS held_backfill_selected_window_class,
               t.continuity_state
                   AS held_backfill_continuity_state,
               t.selected_original_leg_count
                   AS held_backfill_original_leg_count,
               t.selected_quantconnect_leg_count
                   AS held_backfill_quantconnect_leg_count,
               CASE
                 WHEN t.selected_quantconnect_leg_count=
                      t.selected_leg_count
                   THEN 'quantconnect_all_legs'
                 ELSE 'quantconnect_assisted'
               END AS held_backfill_source_mode,
               {sql_literal(COORDINATED_POLICY_ID)}
                   AS held_backfill_label_source
          FROM core_native_outcomes_enriched n
          JOIN shadow_target_structures t USING (structure_id)
        """
    )

    outcome_path = (
        cache_root
        / "signalforge_held_contract_backfill_"
          "shadow_recomputed_outcomes.parquet"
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
            FROM shadow_recomputed_outcomes
           ORDER BY structure_id
        ) TO {sql_literal(temporary_outcome_path.as_posix())}
        (
          FORMAT PARQUET,
          COMPRESSION ZSTD,
          ROW_GROUP_SIZE 100000
        )
        """
    )
    os.replace(temporary_outcome_path, outcome_path)

    lineage_path = (
        cache_root
        / "signalforge_held_contract_backfill_"
          "shadow_quote_lineage.parquet"
    )
    temporary_lineage_path = lineage_path.with_name(
        lineage_path.name + ".tmp"
    )
    if temporary_lineage_path.exists():
        temporary_lineage_path.unlink()
    connection.execute(
        f"""
        COPY (
          SELECT q.*,
                 {sql_literal(BRIDGE_LAYER_ID)}
                     AS synthetic_layer_id,
                 {sql_literal(BRIDGE_LAYER_TYPE)}
                     AS synthetic_layer_type,
                 {sql_literal(BRIDGE_SOURCE_PATH)}
                     AS synthetic_source_path
            FROM shadow_selected_quote_rows q
           ORDER BY structure_id,leg_index
        ) TO {sql_literal(temporary_lineage_path.as_posix())}
        (
          FORMAT PARQUET,
          COMPRESSION ZSTD,
          ROW_GROUP_SIZE 100000
        )
        """
    )
    os.replace(temporary_lineage_path, lineage_path)

    state_rows = connection.execute(
        """
        SELECT data_state,COUNT(*)::BIGINT
          FROM shadow_recomputed_outcomes
         GROUP BY 1
         ORDER BY 1
        """
    ).fetchall()
    state_counts = {
        clean(state): int(count)
        for state, count in state_rows
    }
    complete_count = int(state_counts.get("complete", 0))

    row = connection.execute(
        """
        SELECT
          COUNT(*)::BIGINT,
          COUNT(DISTINCT structure_id)::BIGINT,
          SUM(
              CASE WHEN data_state='complete'
                   THEN 1 ELSE 0 END
          )::BIGINT,
          SUM(
              CASE WHEN data_state<>'complete'
                   THEN 1 ELSE 0 END
          )::BIGINT,
          SUM(
              CASE
                WHEN selected_exit_date
                     <>held_backfill_selected_close_date
                THEN 1 ELSE 0
              END
          )::BIGINT,
          SUM(
              CASE
                WHEN selected_exit_date IS NULL
                THEN 1 ELSE 0
              END
          )::BIGINT,
          SUM(
              CASE
                WHEN data_state='complete'
                     AND (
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
                THEN 1 ELSE 0
              END
          )::BIGINT,
          SUM(
              CASE
                WHEN exact_date_layer_state
                     <>'exact_same_layer_common'
                THEN 1 ELSE 0
              END
          )::BIGINT,
          SUM(
              CASE
                WHEN held_backfill_source_mode=
                     'quantconnect_all_legs'
                THEN 1 ELSE 0
              END
          )::BIGINT,
          SUM(
              CASE
                WHEN held_backfill_source_mode=
                     'quantconnect_assisted'
                THEN 1 ELSE 0
              END
          )::BIGINT
        FROM shadow_recomputed_outcomes
        """
    ).fetchone()

    metrics = {
        "outcome_row_count": int(row[0] or 0),
        "outcome_structure_count": int(row[1] or 0),
        "complete_outcome_count": int(row[2] or 0),
        "noncomplete_outcome_count": int(row[3] or 0),
        "selected_date_mismatch_count": int(row[4] or 0),
        "missing_selected_exit_count": int(row[5] or 0),
        "invalid_complete_economics_count": int(row[6] or 0),
        "non_exact_same_layer_state_count": int(row[7] or 0),
        "quantconnect_all_legs_outcome_count":
            int(row[8] or 0),
        "quantconnect_assisted_outcome_count":
            int(row[9] or 0),
        "state_counts": state_counts,
    }

    bridge = dict(bridge_state.get("bridge") or {})
    probe = dict(bridge_state.get("probe") or {})

    economics_rows = query_dicts(
        connection,
        """
        SELECT strategy,
               held_backfill_source_mode,
               held_backfill_selected_window_class,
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
                   CASE
                     WHEN net_pnl_per_contract_dollars>0
                     THEN 1.0 ELSE 0.0
                   END
               ) AS positive_outcome_fraction
          FROM shadow_recomputed_outcomes
         WHERE data_state='complete'
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    by_year_rows = query_dicts(
        connection,
        """
        SELECT EXTRACT(
                   year
                   FROM CAST(decision_date AS DATE)
               )::INTEGER AS decision_year,
               COUNT(*)::BIGINT AS structure_count,
               AVG(net_pnl_per_contract_dollars)
                   AS average_net_pnl_per_contract_dollars,
               AVG(net_executable_adjusted_return)
                   AS average_net_executable_adjusted_return,
               AVG(
                   CASE
                     WHEN net_pnl_per_contract_dollars>0
                     THEN 1.0 ELSE 0.0
                   END
               ) AS positive_outcome_fraction
          FROM shadow_recomputed_outcomes
         WHERE data_state='complete'
         GROUP BY 1
         ORDER BY 1
        """,
    )
    aggregate_economics = connection.execute(
        """
        SELECT AVG(net_pnl_per_contract_dollars),
               MEDIAN(net_pnl_per_contract_dollars),
               AVG(net_executable_adjusted_return),
               MEDIAN(net_executable_adjusted_return),
               AVG(
                   CASE
                     WHEN net_pnl_per_contract_dollars>0
                     THEN 1.0 ELSE 0.0
                   END
               )
          FROM shadow_recomputed_outcomes
         WHERE data_state='complete'
        """
    ).fetchone()

    outcome_csv_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "shadow_recomputed_outcomes.csv"
    )
    connection.execute(
        f"""
        COPY (
          SELECT *
            FROM shadow_recomputed_outcomes
           ORDER BY structure_id
        ) TO {sql_literal(outcome_csv_path.as_posix())}
        (HEADER, DELIMITER ',')
        """
    )

    lineage_csv_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "shadow_quote_lineage.csv"
    )
    connection.execute(
        f"""
        COPY (
          SELECT *
            FROM shadow_selected_quote_rows
           ORDER BY structure_id,leg_index
        ) TO {sql_literal(lineage_csv_path.as_posix())}
        (HEADER, DELIMITER ',')
        """
    )

    economics_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "shadow_economics_by_strategy_source_window.csv"
    )
    write_csv(economics_path, economics_rows)

    by_year_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "shadow_economics_by_year.csv"
    )
    write_csv(by_year_path, by_year_rows)

    control_mismatch_path = (
        output_dir
        / "signalforge_held_contract_backfill_"
          "shadow_control_mismatches.csv"
    )
    write_csv(
        control_mismatch_path,
        query_dicts(
            connection,
            """
            SELECT *
              FROM control_mismatches
             WHERE mismatch_reason IS NOT NULL
             ORDER BY structure_id
            """,
        ),
    )

    checks = {
        "continuity_summary_exact": True,
        "target_structure_count_exact":
            target_scope["target_structure_count"]
            == EXPECTED_TARGET_STRUCTURES,
        "selected_quote_row_count_exact":
            target_scope["selected_quote_row_count"]
            == EXPECTED_TARGET_LEGS,
        "selected_structure_leg_unique":
            target_scope[
                "selected_structure_leg_duplicate_count"
            ]
            == 0,
        "selected_quote_contract_exact":
            all(
                value == 0
                for key, value
                in selected_quote_contract.items()
                if key != "validated_quote_row_count"
            )
            and selected_quote_contract[
                "validated_quote_row_count"
            ]
            == EXPECTED_TARGET_LEGS,
        "projection_structure_count_exact":
            projection["projected_structure_count"]
            == EXPECTED_TARGET_STRUCTURES,
        "projection_target_dates_exact":
            projection["target_exit_date_mismatch_count"]
            == 0,
        "projection_holding_periods_exact":
            projection["holding_period_mismatch_count"]
            == 0,
        "reference_selected_rows_exact":
            reference_selected["reference_row_count"]
            == EXPECTED_TARGET_STRUCTURES,
        "reference_selected_structures_exact":
            reference_selected["reference_structure_count"]
            == EXPECTED_TARGET_STRUCTURES,
        "reference_selected_values_valid":
            reference_selected[
                "invalid_required_value_count"
            ]
            == 0,
        "reference_selected_dates_valid":
            reference_selected[
                "invalid_date_geometry_count"
            ]
            == 0,
        "reference_selected_holding_periods_exact":
            reference_selected[
                "holding_period_mismatch_count"
            ]
            == 0,
        "reference_selected_leg_counts_exact":
            reference_selected[
                "selected_leg_count_mismatch_count"
            ]
            == 0,
        "bridge_selected_leg_count_exact":
            bridge.get("selected_structure_leg_count")
            == EXPECTED_TARGET_LEGS,
        "bridge_price_conflicts_zero":
            bridge.get("price_conflict_identity_count")
            == 0,
        "bridge_scope_quote_rows_exact":
            probe.get("exact_bridge_quote_row_count")
            == EXPECTED_TARGET_LEGS,
        "bridge_scope_structures_exact":
            probe.get("exact_bridge_structure_count")
            == EXPECTED_TARGET_STRUCTURES,
        "bridge_scope_structure_legs_exact":
            probe.get("exact_bridge_structure_leg_count")
            == EXPECTED_TARGET_LEGS,
        "bridge_scope_missing_exit_zero":
            probe.get(
                "missing_selected_exit_planning_count"
            )
            == 0,
        "bridge_scope_contract_only_zero":
            probe.get("contract_only_planning_count")
            == 0,
        "native_engine_callback_count_exact":
            int(bridge_state.get("scope_call_count") or 0)
            == 2,
        "outcome_rows_exact":
            metrics["outcome_row_count"]
            == EXPECTED_TARGET_STRUCTURES,
        "outcome_structures_exact":
            metrics["outcome_structure_count"]
            == EXPECTED_TARGET_STRUCTURES,
        "all_recomputed_outcomes_complete":
            metrics["complete_outcome_count"]
            == EXPECTED_TARGET_STRUCTURES,
        "noncomplete_outcomes_zero":
            metrics["noncomplete_outcome_count"] == 0,
        "selected_dates_exact":
            metrics["selected_date_mismatch_count"] == 0,
        "selected_exits_present":
            metrics["missing_selected_exit_count"] == 0,
        "complete_economics_valid":
            metrics["invalid_complete_economics_count"] == 0,
        "exact_same_layer_bridge_state":
            metrics["non_exact_same_layer_state_count"] == 0,
        "source_mode_counts_reconcile":
            metrics[
                "quantconnect_all_legs_outcome_count"
            ]
            + metrics[
                "quantconnect_assisted_outcome_count"
            ]
            == EXPECTED_TARGET_STRUCTURES,
        "original_control_baseline_rows_exact":
            control["baseline_row_count"]
            == EXPECTED_ORIGINAL_CONTROL_BASELINE,
        "original_control_overlap_exact":
            control["baseline_overlap_count"]
            == EXPECTED_ORIGINAL_CONTROL_BASELINE,
        "original_control_parity_exact":
            control["mismatch_count"] == 0,
        "canonical_quote_warehouse_not_mutated": True,
        "canonical_outcome_stream_not_mutated": True,
        "portfolio_replay_not_performed": True,
        "expectancy_training_not_performed": True,
        "promotion_or_commit_not_performed": True,
    }
    failed_checks = sorted(
        key for key, passed in checks.items() if not passed
    )
    blockers = [
        f"failed_check:{key}"
        for key in failed_checks
    ]

    projected_complete = (
        CURRENT_COMPLETE_WINNERS
        + metrics["complete_outcome_count"]
    )
    projected_remaining = (
        CURRENT_NONCOMPLETE_WINNERS
        - metrics["complete_outcome_count"]
    )

    summary = {
        "adapter_type":
            "grouped_selected_held_contract_backfill_"
            "shadow_outcome_recompute_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": 2,
        "warnings": [
            (
                "Recomputed outcomes remain shadow artifacts until "
                "a separate merge audit is authorized."
            ),
            (
                "Portfolio performance must continue to report "
                "observed outcome coverage."
            ),
        ],
        "checks": checks,
        "inputs": {
            "continuity_summary_path":
                str(inputs["continuity_summary_path"]),
            "continuity_summary_sha256":
                sha256(inputs["continuity_summary_path"]),
            "selected_leg_scope_path":
                str(inputs["selected_leg_scope_path"]),
            "selected_leg_scope_sha256":
                sha256(inputs["selected_leg_scope_path"]),
            "structure_continuity_path":
                str(inputs["structure_continuity_path"]),
            "structure_continuity_sha256":
                sha256(inputs["structure_continuity_path"]),
            "selected_structure_dates_path":
                str(inputs["selected_structure_dates_path"]),
            "selected_structure_dates_sha256":
                sha256(inputs["selected_structure_dates_path"]),
            "selected_quote_rows_path":
                str(inputs["selected_quote_rows_path"]),
            "selected_quote_rows_sha256":
                sha256(inputs["selected_quote_rows_path"]),
            "selected_quote_parquet_path":
                str(inputs["selected_quote_parquet_path"]),
            "selected_quote_parquet_sha256":
                sha256(inputs["selected_quote_parquet_path"]),
            "structure_continuity_parquet_path":
                str(inputs[
                    "structure_continuity_parquet_path"
                ]),
            "structure_continuity_parquet_sha256":
                sha256(
                    inputs[
                        "structure_continuity_parquet_path"
                    ]
                ),
            "parity_source_path":
                str(inputs["parity_source"]),
            "parity_source_sha256":
                sha256(inputs["parity_source"]),
            "exact_date_engine_path":
                str(inputs["engine_source"]),
            "exact_date_engine_sha256":
                sha256(inputs["engine_source"]),
            "quotes_valid_path":
                str(inputs["quotes_valid_path"]),
            "quotes_valid_sha256":
                sha256(inputs["quotes_valid_path"]),
            "baseline_path": str(inputs["baseline_path"]),
            "baseline_sha256":
                sha256(inputs["baseline_path"]),
        },
        "policy_contract": {
            "coordinated_policy_id":
                COORDINATED_POLICY_ID,
            "native_economic_policy_id":
                ECONOMIC_POLICY_ID,
            "reference_policy_id":
                REFERENCE_POLICY_ID,
            "bridge_layer_id": BRIDGE_LAYER_ID,
            "selected_close_date_is_prescribed_target": True,
            "holding_period_recomputed_to_selected_date": True,
            "one_synthetic_common_layer_for_native_engine": True,
            "original_quote_lineage_retained_separately": True,
            "outcome_economics_used_to_select_dates": False,
        },
        "target_scope": target_scope,
        "selected_quote_contract":
            selected_quote_contract,
        "projection": projection,
        "reference_selected": reference_selected,
        "bridge": bridge,
        "bridge_probe": probe,
        "engine_result": engine_result,
        "metrics": metrics,
        "aggregate_economics": {
            "average_net_pnl_per_contract_dollars":
                (
                    float(aggregate_economics[0])
                    if aggregate_economics[0] is not None
                    else None
                ),
            "median_net_pnl_per_contract_dollars":
                (
                    float(aggregate_economics[1])
                    if aggregate_economics[1] is not None
                    else None
                ),
            "average_net_executable_adjusted_return":
                (
                    float(aggregate_economics[2])
                    if aggregate_economics[2] is not None
                    else None
                ),
            "median_net_executable_adjusted_return":
                (
                    float(aggregate_economics[3])
                    if aggregate_economics[3] is not None
                    else None
                ),
            "positive_outcome_fraction":
                (
                    float(aggregate_economics[4])
                    if aggregate_economics[4] is not None
                    else None
                ),
        },
        "coverage_projection": {
            "current_complete_selected_winner_count":
                CURRENT_COMPLETE_WINNERS,
            "recomputed_complete_structure_count":
                metrics["complete_outcome_count"],
            "projected_complete_selected_winner_count":
                projected_complete,
            "projected_complete_selected_winner_fraction":
                projected_complete / TOTAL_SELECTED_WINNERS,
            "projected_remaining_noncomplete_winner_count":
                projected_remaining,
        },
        "control": control,
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "shadow_outcome_parquet":
                str(outcome_path),
            "shadow_outcome_parquet_sha256":
                sha256(outcome_path),
            "shadow_quote_lineage_parquet":
                str(lineage_path),
            "shadow_quote_lineage_parquet_sha256":
                sha256(lineage_path),
        },
        "paths": {
            "outcomes": str(outcome_csv_path),
            "quote_lineage": str(lineage_csv_path),
            "economics_by_strategy_source_window":
                str(economics_path),
            "economics_by_year": str(by_year_path),
            "control_mismatches":
                str(control_mismatch_path),
        },
        "assessment": {
            "shadow_outcome_recompute_completed":
                not blockers,
            "shadow_outcome_merge_authorized":
                not blockers,
            "shadow_outcome_merge_scope":
                (
                    "data_state=complete rows from the pinned "
                    "1,279-structure recompute only"
                ),
            "canonical_outcome_fill_authorized": False,
            "canonical_quote_ingestion_authorized": False,
            "portfolio_replay_authorized": False,
            "expectancy_training_authorized": False,
        },
        "authorization": {
            "canonical_quote_warehouse_mutated": False,
            "canonical_outcome_stream_mutated": False,
            "outcomes_materialized_to_shadow_cache": True,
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
          "backfill_shadow_outcome_recompute_summary.json"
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
          "backfill_shadow_outcome_recompute_report.md"
    )
    report_path.write_text(
        "\n".join(
            [
                "# Held-contract backfill shadow outcome recompute",
                "",
                f"- Ready: **{not blockers}**",
                f"- Blockers: **{len(blockers)}**",
                (
                    "- Target structures: "
                    f"**{EXPECTED_TARGET_STRUCTURES:,}**"
                ),
                (
                    "- Complete recomputed outcomes: "
                    f"**{metrics['complete_outcome_count']:,}**"
                ),
                (
                    "- Projected selected-winner coverage: "
                    f"**{projected_complete:,}/{TOTAL_SELECTED_WINNERS:,} "
                    f"({projected_complete / TOTAL_SELECTED_WINNERS:.3%})**"
                ),
                (
                    "- Remaining noncomplete selected winners: "
                    f"**{projected_remaining:,}**"
                ),
                "",
                "## Boundary",
                "",
                "- Outcomes were written only to a shadow cache.",
                "- Canonical quotes and outcomes were not changed.",
                "- Portfolio replay and expectancy training were not run.",
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    connection.close()
    return summary
