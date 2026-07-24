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
    multi_expiration_coordinated_close_policy_economic_preflight as preflight,
)

SCHEMA_VERSION = (
    "signalforge_multi_expiration_coordinated_close_residual_diagnostic.v1"
)
ARTIFACT_TYPE = (
    "signalforge_multi_expiration_coordinated_close_residual_diagnostic"
)

EXPECTED_PREFLIGHT_SOURCE_SHA256 = (
    "bd488a39b27e200b5984a198df76f0710c4b24ae4b2d38e903ac6923442e4911"
)
EXPECTED_PREFLIGHT_SUMMARY_SHA256 = (
    "6929c2ebc73a6c21315e9847d2f59f7c061ba94254f96ca0dedca7c2a03822ef"
)
EXPECTED_SELECTED_ROWS = 739_283
EXPECTED_COMPLETE_ROWS = 642_599
EXPECTED_NON_COMPLETE_ROWS = 96_684
EXPECTED_SELECTED_DATE_MISMATCHES = 10_067
EXPECTED_MISSING_COMMON_DATE = 95_935
EXPECTED_CONTRACT_ONLY_ROWS = 0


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


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _latest_expected_preflight_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_multi_expiration_coordinated_close_"
        "policy_economic_preflight_summary.json"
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
        blockers = set(value.get("blockers") or [])
        if (
            not bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 3
            and int(metrics.get("selected_structure_count") or 0)
            == EXPECTED_SELECTED_ROWS
            and int(metrics.get("complete_outcome_count") or 0)
            == EXPECTED_COMPLETE_ROWS
            and int(metrics.get("non_complete_outcome_count") or 0)
            == EXPECTED_NON_COMPLETE_ROWS
            and int(metrics.get("selected_exit_date_mismatch_count") or 0)
            == EXPECTED_SELECTED_DATE_MISMATCHES
            and int(metrics.get("missing_common_date_count") or 0)
            == EXPECTED_MISSING_COMMON_DATE
            and int(metrics.get("multi_expiration_contract_only_count") or 0)
            == EXPECTED_CONTRACT_ONLY_ROWS
            and blockers
            == {
                "selected_exit_date_exact",
                "no_exit_at_or_after_first_expiration",
                "no_missing_common_date_after_selected_policy",
            }
        ):
            return path, value
    raise FileNotFoundError(
        f"No expected blocked {filename} was found."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    source_path = Path(inspect.getsourcefile(preflight) or "")
    if not source_path.is_file():
        raise FileNotFoundError(
            f"Installed economic-preflight source is unavailable: {source_path}"
        )
    actual_source_hash = sha256(source_path)
    if actual_source_hash != EXPECTED_PREFLIGHT_SOURCE_SHA256:
        raise ValueError(
            "Installed economic-preflight source changed: "
            f"expected {EXPECTED_PREFLIGHT_SOURCE_SHA256}, "
            f"found {actual_source_hash}"
        )

    summary_path, summary = _latest_expected_preflight_summary(repo_root)
    actual_summary_hash = sha256(summary_path)
    if actual_summary_hash != EXPECTED_PREFLIGHT_SUMMARY_SHA256:
        raise ValueError(
            "Economic-preflight summary changed: "
            f"expected {EXPECTED_PREFLIGHT_SUMMARY_SHA256}, "
            f"found {actual_summary_hash}"
        )

    outcome_path = Path(
        clean((summary.get("cache") or {}).get("selected_outcome_path"))
    )
    expected_outcome_hash = clean(
        (summary.get("cache") or {}).get("selected_outcome_sha256")
    )
    if not outcome_path.is_file():
        raise FileNotFoundError(
            f"Shadow preflight outcomes are missing: {outcome_path}"
        )
    actual_outcome_hash = sha256(outcome_path)
    if actual_outcome_hash != expected_outcome_hash:
        raise ValueError(
            "Shadow outcome cache changed: "
            f"expected {expected_outcome_hash}, found {actual_outcome_hash}"
        )

    base_inputs = preflight.discover_inputs(repo_root)
    return {
        **base_inputs,
        "preflight_source_path": source_path,
        "preflight_summary_path": summary_path,
        "preflight_summary": summary,
        "outcome_path": outcome_path,
        "outcome_sha256": actual_outcome_hash,
    }


def build_diagnostic_scope(
    connection: Any,
) -> tuple[str, dict[str, int]]:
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
               {sql_literal(preflight.POLICY_ID)}
        """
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
    return preflight._build_policy_scope(connection)


def create_exact_date_coverage(connection: Any) -> None:
    connection.execute(
        """
        CREATE TEMP TABLE exact_date_layer_coverage AS
        WITH exact_quotes AS (
            SELECT q.structure_id,
                   q.layer_id,
                   q.layer_type,
                   q.source_path,
                   COUNT(DISTINCT q.leg_index)::INTEGER
                       AS layer_leg_count
              FROM policy_leg_quotes q
              JOIN selected_policy_rows r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
             GROUP BY 1,2,3,4
        ),
        exact_overall AS (
            SELECT structure_id,
                   COUNT(DISTINCT leg_index)::INTEGER
                       AS exact_overall_leg_count,
                   COUNT(DISTINCT layer_id)::INTEGER
                       AS exact_layer_count
              FROM policy_leg_quotes q
              JOIN selected_policy_rows r USING (structure_id)
             WHERE q.quote_date=r.selected_close_date
             GROUP BY 1
        ),
        exact_same_layer AS (
            SELECT structure_id,
                   MAX(layer_leg_count)::INTEGER
                       AS exact_max_same_layer_leg_count,
                   SUM(
                       CASE WHEN layer_leg_count=r.selected_leg_count
                            THEN 1 ELSE 0 END
                   )::INTEGER AS exact_complete_layer_count
              FROM exact_quotes e
              JOIN selected_policy_rows r USING (structure_id)
             GROUP BY 1
        )
        SELECT r.structure_id,
               r.selected_leg_count,
               COALESCE(o.exact_overall_leg_count,0)
                   AS exact_overall_leg_count,
               COALESCE(o.exact_layer_count,0)
                   AS exact_layer_count,
               COALESCE(s.exact_max_same_layer_leg_count,0)
                   AS exact_max_same_layer_leg_count,
               COALESCE(s.exact_complete_layer_count,0)
                   AS exact_complete_layer_count,
               CASE
                 WHEN COALESCE(o.exact_overall_leg_count,0)
                          <r.selected_leg_count
                   THEN 'exact_date_missing_one_or_more_legs'
                 WHEN COALESCE(s.exact_complete_layer_count,0)>0
                   THEN 'exact_same_layer_common'
                 ELSE 'exact_cross_layer_only'
               END AS exact_date_layer_state
          FROM selected_policy_rows r
          LEFT JOIN exact_overall o USING (structure_id)
          LEFT JOIN exact_same_layer s USING (structure_id)
        """
    )


def create_residual_classification(connection: Any) -> None:
    connection.execute(
        """
        CREATE TEMP TABLE residual_classification AS
        SELECT r.structure_id,
               r.source_strategy_candidate_id,
               r.symbol,
               r.decision_date,
               r.decision_year,
               r.strategy,
               r.holding_period_days,
               r.is_current_control,
               r.close_source,
               r.selected_close_date
                   AS prespecified_coordinated_close_date,
               r.earliest_expiration
                   AS original_earliest_expiration,
               r.latest_expiration
                   AS original_latest_expiration,
               p.selected_exit_date AS parity_selected_exit_date,
               p.data_state,
               DATE_DIFF(
                   'day',
                   r.selected_close_date,
                   p.selected_exit_date
               )::INTEGER AS parity_minus_prespecified_days,
               CASE
                 WHEN p.selected_exit_date IS NULL
                   THEN 'no_parity_selected_exit'
                 WHEN p.selected_exit_date=r.selected_close_date
                   THEN 'exact_prespecified_exit'
                 WHEN p.selected_exit_date>r.selected_close_date
                   THEN 'later_than_prespecified_exit'
                 ELSE 'earlier_than_prespecified_exit'
               END AS exit_date_relation,
               CASE
                 WHEN p.selected_exit_date IS NULL
                   THEN 'no_exit'
                 WHEN p.selected_exit_date<r.earliest_expiration
                   THEN 'strictly_before_first_expiration'
                 WHEN p.selected_exit_date=r.earliest_expiration
                   THEN 'on_first_expiration'
                 ELSE 'after_first_expiration'
               END AS first_expiration_relation,
               c.exact_overall_leg_count,
               c.exact_layer_count,
               c.exact_max_same_layer_leg_count,
               c.exact_complete_layer_count,
               c.exact_date_layer_state,
               CASE
                 WHEN p.data_state=
                          'partial_missing_target_through_forward_common_date'
                      AND c.exact_date_layer_state='exact_cross_layer_only'
                   THEN 'missing_same_layer_but_exact_cross_layer_available'
                 WHEN p.data_state=
                          'partial_missing_target_through_forward_common_date'
                      AND c.exact_date_layer_state=
                          'exact_date_missing_one_or_more_legs'
                   THEN 'missing_exact_quote_coverage_in_parity_source'
                 WHEN p.data_state='complete'
                      AND p.selected_exit_date<>r.selected_close_date
                      AND c.exact_date_layer_state='exact_cross_layer_only'
                   THEN 'later_same_layer_after_exact_cross_layer'
                 WHEN p.data_state='complete'
                      AND p.selected_exit_date<>r.selected_close_date
                      AND c.exact_date_layer_state='exact_same_layer_common'
                   THEN 'parity_did_not_choose_available_exact_same_layer'
                 WHEN p.data_state='complete'
                      AND p.selected_exit_date=r.selected_close_date
                   THEN 'complete_exact_prespecified'
                 WHEN p.data_state<>'complete'
                   THEN 'other_non_complete_execution_or_risk_state'
                 ELSE 'other_complete_date_state'
               END AS residual_class
          FROM selected_policy_rows r
          JOIN policy_planning_outcomes p USING (structure_id)
          JOIN exact_date_layer_coverage c USING (structure_id)
        """
    )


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

    inputs = discover_inputs(repo_root)
    connection = preflight._open_connection(
        inputs=inputs,
        temp_directory=(
            repo_root
            / "artifacts"
            / "multi_expiration_coordinated_close_residual_diagnostic"
            / "duckdb_tmp"
        ),
        threads=threads,
        memory_limit=memory_limit,
    )

    print("[diagnostic] rebuilding pinned shadow parity scope", flush=True)
    projection_mode, state_counts = build_diagnostic_scope(connection)
    print("[diagnostic] classifying exact-date source-layer coverage", flush=True)
    create_exact_date_coverage(connection)
    create_residual_classification(connection)

    overall = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state=
                              'partial_missing_target_through_forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN data_state='complete'
                              AND parity_selected_exit_date<>
                                  prespecified_coordinated_close_date
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN first_expiration_relation=
                              'on_first_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN first_expiration_relation=
                              'after_first_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN exact_date_layer_state=
                              'exact_same_layer_common'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN exact_date_layer_state=
                              'exact_cross_layer_only'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN exact_date_layer_state=
                              'exact_date_missing_one_or_more_legs'
                        THEN 1 ELSE 0 END)::BIGINT
          FROM residual_classification
        """
    ).fetchone()

    residual_rows = _query_dicts(
        connection,
        """
        SELECT residual_class,
               COUNT(*)::BIGINT AS structure_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT AS complete_count,
               SUM(CASE WHEN parity_selected_exit_date<>
                              prespecified_coordinated_close_date
                        THEN 1 ELSE 0 END)::BIGINT
                   AS selected_date_mismatch_count,
               SUM(CASE WHEN first_expiration_relation=
                              'on_first_expiration'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS on_first_expiration_count,
               MEDIAN(parity_minus_prespecified_days)
                   AS median_parity_minus_prespecified_days,
               MAX(parity_minus_prespecified_days)
                   AS maximum_parity_minus_prespecified_days
          FROM residual_classification
         GROUP BY 1
         ORDER BY structure_count DESC,1
        """,
    )
    layer_state_rows = _query_dicts(
        connection,
        """
        SELECT exact_date_layer_state,
               COUNT(*)::BIGINT AS structure_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT AS complete_count,
               SUM(CASE WHEN data_state=
                              'partial_missing_target_through_forward_common_date'
                        THEN 1 ELSE 0 END)::BIGINT AS missing_common_date_count,
               SUM(CASE WHEN parity_selected_exit_date<>
                              prespecified_coordinated_close_date
                        THEN 1 ELSE 0 END)::BIGINT
                   AS selected_date_mismatch_count
          FROM residual_classification
         GROUP BY 1
         ORDER BY structure_count DESC,1
        """,
    )
    displacement_rows = _query_dicts(
        connection,
        """
        SELECT residual_class,
               parity_minus_prespecified_days,
               first_expiration_relation,
               COUNT(*)::BIGINT AS structure_count
          FROM residual_classification
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    source_rows = _query_dicts(
        connection,
        """
        SELECT close_source,
               residual_class,
               exact_date_layer_state,
               COUNT(*)::BIGINT AS structure_count
          FROM residual_classification
         GROUP BY 1,2,3
         ORDER BY structure_count DESC,1,2,3
        """,
    )
    strategy_rows = _query_dicts(
        connection,
        """
        SELECT strategy,
               holding_period_days,
               residual_class,
               COUNT(*)::BIGINT AS structure_count
          FROM residual_classification
         GROUP BY 1,2,3
         ORDER BY structure_count DESC,1,2,3
        """,
    )
    year_rows = _query_dicts(
        connection,
        """
        SELECT decision_year,
               residual_class,
               COUNT(*)::BIGINT AS structure_count
          FROM residual_classification
         GROUP BY 1,2
         ORDER BY 1,structure_count DESC,2
        """,
    )
    candidate_rows = _query_dicts(
        connection,
        """
        SELECT CASE WHEN is_current_control THEN 'current_control'
                    ELSE 'expanded_alternative' END AS candidate_type,
               residual_class,
               COUNT(*)::BIGINT AS structure_count
          FROM residual_classification
         GROUP BY 1,2
         ORDER BY 1,structure_count DESC,2
        """,
    )
    layer_rows = _query_dicts(
        connection,
        """
        SELECT r.residual_class,
               q.layer_type,
               q.layer_id,
               COUNT(DISTINCT q.structure_id)::BIGINT
                   AS structure_count,
               COUNT(*)::BIGINT AS quote_leg_row_count
          FROM residual_classification r
          JOIN policy_leg_quotes q USING (structure_id)
         WHERE q.quote_date=r.prespecified_coordinated_close_date
           AND r.residual_class IN (
               'missing_same_layer_but_exact_cross_layer_available',
               'later_same_layer_after_exact_cross_layer',
               'parity_did_not_choose_available_exact_same_layer',
               'missing_exact_quote_coverage_in_parity_source'
           )
         GROUP BY 1,2,3
         ORDER BY structure_count DESC,1,2,3
         LIMIT 1000
        """,
    )
    sample_rows = _query_dicts(
        connection,
        """
        SELECT *
          FROM residual_classification
         WHERE residual_class<>'complete_exact_prespecified'
         ORDER BY residual_class,decision_date,structure_id
         LIMIT 1000
        """,
    )

    paths = {
        "residual_classes":
            output_dir
            / "signalforge_multi_expiration_residual_classes.csv",
        "exact_date_layer_states":
            output_dir
            / "signalforge_multi_expiration_exact_date_layer_states.csv",
        "displacements":
            output_dir
            / "signalforge_multi_expiration_residual_displacements.csv",
        "by_close_source":
            output_dir
            / "signalforge_multi_expiration_residual_by_close_source.csv",
        "by_strategy_horizon":
            output_dir
            / "signalforge_multi_expiration_residual_by_strategy_horizon.csv",
        "by_year":
            output_dir
            / "signalforge_multi_expiration_residual_by_year.csv",
        "by_candidate_type":
            output_dir
            / "signalforge_multi_expiration_residual_by_candidate_type.csv",
        "source_layers":
            output_dir
            / "signalforge_multi_expiration_residual_source_layers.csv",
        "samples":
            output_dir
            / "signalforge_multi_expiration_residual_samples.csv",
    }
    write_csv(paths["residual_classes"], residual_rows)
    write_csv(paths["exact_date_layer_states"], layer_state_rows)
    write_csv(paths["displacements"], displacement_rows)
    write_csv(paths["by_close_source"], source_rows)
    write_csv(paths["by_strategy_horizon"], strategy_rows)
    write_csv(paths["by_year"], year_rows)
    write_csv(paths["by_candidate_type"], candidate_rows)
    write_csv(paths["source_layers"], layer_rows)
    write_csv(paths["samples"], sample_rows)

    summary_state_counts = (
        inputs["preflight_summary"].get("metrics") or {}
    ).get("state_counts") or {}
    reconstructed_state_counts = {
        clean(state): int(count)
        for state, count in state_counts.items()
    }

    checks = {
        "selected_rows_exact":
            int(overall[0]) == EXPECTED_SELECTED_ROWS,
        "selected_ids_unique":
            int(overall[1]) == EXPECTED_SELECTED_ROWS,
        "complete_rows_exact":
            int(overall[2] or 0) == EXPECTED_COMPLETE_ROWS,
        "missing_common_date_exact":
            int(overall[3] or 0) == EXPECTED_MISSING_COMMON_DATE,
        "selected_date_mismatches_exact":
            int(overall[4] or 0) == EXPECTED_SELECTED_DATE_MISMATCHES,
        "contract_only_zero":
            int(
                reconstructed_state_counts.get(
                    "multi_expiration_contract_only",
                    0,
                )
            )
            == 0,
        "state_counts_reconstructed":
            reconstructed_state_counts
            == {
                clean(state): int(count)
                for state, count in summary_state_counts.items()
            },
        "exact_date_layer_classification_complete":
            int(overall[7] or 0)
            + int(overall[8] or 0)
            + int(overall[9] or 0)
            == EXPECTED_SELECTED_ROWS,
        "residual_classification_complete":
            sum(
                int(row["structure_count"])
                for row in residual_rows
            )
            == EXPECTED_SELECTED_ROWS,
        "source_hash_pinned":
            sha256(inputs["preflight_source_path"])
            == EXPECTED_PREFLIGHT_SOURCE_SHA256,
        "summary_hash_pinned":
            sha256(inputs["preflight_summary_path"])
            == EXPECTED_PREFLIGHT_SUMMARY_SHA256,
        "outcome_hash_pinned":
            sha256(inputs["outcome_path"])
            == inputs["outcome_sha256"],
        "canonical_mutation_not_performed": True,
        "outcome_merge_not_performed": True,
        "expectancy_not_rebuilt": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    cross_layer_count = int(overall[8] or 0)
    exact_missing_count = int(overall[9] or 0)
    on_expiration_count = int(overall[5] or 0)
    after_expiration_count = int(overall[6] or 0)

    summary_path = output_dir / (
        "signalforge_multi_expiration_coordinated_close_"
        "residual_diagnostic_summary.json"
    )
    summary = {
        "adapter_type":
            "multi_expiration_coordinated_close_residual_diagnostic_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "preflight_source_path":
                str(inputs["preflight_source_path"]),
            "preflight_source_sha256":
                sha256(inputs["preflight_source_path"]),
            "preflight_summary_path":
                str(inputs["preflight_summary_path"]),
            "preflight_summary_sha256":
                sha256(inputs["preflight_summary_path"]),
            "shadow_outcome_path": str(inputs["outcome_path"]),
            "shadow_outcome_sha256": inputs["outcome_sha256"],
            "reference_selected_parquet_glob":
                inputs["selected_glob"],
            "quotes_path": str(inputs["quotes_path"]),
            "quotes_sha256": sha256(inputs["quotes_path"]),
        },
        "metrics": {
            "selected_structure_count": int(overall[0]),
            "complete_outcome_count": int(overall[2] or 0),
            "missing_common_date_count": int(overall[3] or 0),
            "selected_exit_date_mismatch_count":
                int(overall[4] or 0),
            "selected_exit_on_first_expiration_count":
                on_expiration_count,
            "selected_exit_after_first_expiration_count":
                after_expiration_count,
            "exact_same_layer_common_count":
                int(overall[7] or 0),
            "exact_cross_layer_only_count": cross_layer_count,
            "exact_date_missing_leg_count": exact_missing_count,
            "reconstructed_state_counts":
                reconstructed_state_counts,
            "projection_mode": projection_mode,
        },
        "assessment": {
            "diagnostic_complete": not blockers,
            "economic_preflight_ready": False,
            "native_engine_change_authorized": False,
            "cross_layer_policy_decision_required":
                cross_layer_count > 0,
            "strict_pre_expiration_boundary_correction_required":
                on_expiration_count > 0
                or after_expiration_count > 0,
            "quote_cache_or_identity_reconciliation_required":
                exact_missing_count > 0,
            "interpretation": (
                "The diagnostic separates three independent questions: whether "
                "the prespecified date has all legs in one source layer, whether "
                "the parity engine moved to a later same-layer date, and whether "
                "the selected exit reached the first expiration. No source-layer "
                "relaxation or expiration-boundary change is authorized by this "
                "stage."
            ),
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "use the residual classes to lock one explicit source-layer policy "
            "and one strict pre-expiration boundary rule, then build a narrow "
            "native coordinated-close economic parity stage. Do not merge "
            "outcomes or rebuild expectancy yet."
            if not blockers
            else "resolve residual diagnostic blockers before changing economic logic."
        ),
        "canonical_mutation_policy": "none",
        "economic_outcomes_recomputed": True,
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
    preflight._drop_scope(connection, "policy")
    connection.close()

    print("", flush=True)
    print(
        "--- multi-expiration coordinated-close residual diagnostic compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"selected_structure_count: {int(overall[0]):,}", flush=True)
    print(
        f"selected_exit_date_mismatch_count: {int(overall[4] or 0):,}",
        flush=True,
    )
    print(
        f"missing_common_date_count: {int(overall[3] or 0):,}",
        flush=True,
    )
    print(
        f"exact_cross_layer_only_count: {cross_layer_count:,}",
        flush=True,
    )
    print(
        f"exact_date_missing_leg_count: {exact_missing_count:,}",
        flush=True,
    )
    print(
        f"selected_exit_on_first_expiration_count: {on_expiration_count:,}",
        flush=True,
    )
    print("economic_preflight_ready: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
