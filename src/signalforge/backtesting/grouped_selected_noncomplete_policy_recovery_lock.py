from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SCHEMA_VERSION = (
    "signalforge_grouped_selected_noncomplete_policy_recovery_lock.v1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_noncomplete_policy_recovery_lock"
)

EXPECTED_GRID_SUMMARY_SHA256 = (
    "f7b3dac056a9078ab755f91b1b410c53f7b1509ac417bfa586214f125e015f27"
)
EXPECTED_GRID_SOURCE_SHA256 = (
    "c0cfc2abdbfaf69c61f52d8714bc782d44ccb340b755f9d7424621c36d631481"
)

EXPECTED_SELECTED_WINNERS = 7_150
EXPECTED_CURRENT_COMPLETE_WINNERS = 4_952
EXPECTED_NONCOMPLETE_WINNERS = 2_198

SELECTED_SAME_POLICY_ID = "same_f15_x1_p05_s2000"
SELECTED_MULTI_POLICY_ID = "multi_f15_p10_s4000"

EXPECTED_SAME_RECOVERABLE = 152
EXPECTED_SAME_FORWARD = 64
EXPECTED_SAME_CROSS_LAYER = 88
EXPECTED_SAME_PRIOR = 0
EXPECTED_SAME_CONTROLS = 28
EXPECTED_SAME_ALTERNATIVES = 124

EXPECTED_MULTI_RECOVERABLE = 42
EXPECTED_MULTI_FORWARD = 6
EXPECTED_MULTI_PRIOR = 36
EXPECTED_MULTI_CONTROLS = 1
EXPECTED_MULTI_ALTERNATIVES = 41

EXPECTED_COMBINED_RECOVERABLE = 194
EXPECTED_REMAINING_NONCOMPLETE = 2_004
EXPECTED_POTENTIAL_COMPLETE = 5_146

REVIEW_ENVELOPE_RECOVERABLE = 801
REVIEW_MULTI_ENVELOPE_RECOVERABLE = 43

LOCK_RATIONALE = {
    "same_expiration": {
        "policy_id": SELECTED_SAME_POLICY_ID,
        "rule": (
            "add deterministic exact-date cross-layer provenance and use "
            "the fully audited common-layer forward window through day 15, "
            "while preserving the previously locked five-day/20-percent "
            "prior-close bound"
        ),
        "outcome_blind": True,
        "prior_close_bound_changed": False,
        "reason": (
            "This recovers the 88 exact cross-layer cases and all 64 "
            "known day-11-through-day-15 common-layer cases without "
            "broadening early-close semantics."
        ),
    },
    "multi_expiration": {
        "policy_id": SELECTED_MULTI_POLICY_ID,
        "rule": (
            "use a 15-day forward cap and a 10-day/40-percent prior-close "
            "cap under coordinated multi-expiration close precedence"
        ),
        "outcome_blind": True,
        "reason": (
            "This is the bounded elbow: it recovers 42 of the 43 cases "
            "in the broad 20-day/15-day-50-percent review envelope. "
            "Extending forward from 15 to 20 days adds only one case, "
            "and relaxing prior close from 10-day/40-percent to "
            "15-day/50-percent adds none."
        ),
    },
}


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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _latest_ready_grid_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_noncomplete_"
        "policy_recovery_grid_summary.json"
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
            and int(metrics.get("selected_noncomplete_count") or 0)
            == EXPECTED_NONCOMPLETE_WINNERS
            and int(metrics.get("same_policy_count") or 0) == 48
            and int(metrics.get("multi_policy_count") or 0) == 12
            and int(
                metrics.get(
                    "combined_review_envelope_candidate_count"
                )
                or 0
            )
            == REVIEW_ENVELOPE_RECOVERABLE
            and bool(
                assessment.get("policy_decision_lock_authorized")
            )
            and not bool(
                assessment.get("economic_preflight_authorized")
            )
            and not bool(value.get("policy_selected"))
            and sha256(path) == EXPECTED_GRID_SUMMARY_SHA256
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready pinned {filename} satisfied the policy-lock contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_ready_grid_summary(repo_root)

    source_path = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_noncomplete_policy_recovery_grid.py"
    )
    if not source_path.is_file():
        raise FileNotFoundError(
            f"Policy recovery grid source is missing: {source_path}"
        )
    actual_source_hash = sha256(source_path)
    if actual_source_hash != EXPECTED_GRID_SOURCE_SHA256:
        raise ValueError(
            "Policy recovery grid source changed: "
            f"expected {EXPECTED_GRID_SOURCE_SHA256}, "
            f"found {actual_source_hash}"
        )

    cache = summary.get("cache") or {}
    same_path = Path(clean(cache.get("same_policy_evaluations_path")))
    same_hash = clean(cache.get("same_policy_evaluations_sha256"))
    multi_path = Path(clean(cache.get("multi_policy_evaluations_path")))
    multi_hash = clean(cache.get("multi_policy_evaluations_sha256"))

    for label, path, expected_hash in (
        ("same policy evaluations", same_path, same_hash),
        ("multi policy evaluations", multi_path, multi_hash),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"Missing {label}: {path}")
        actual_hash = sha256(path)
        if not expected_hash or actual_hash != expected_hash:
            raise ValueError(
                f"{label} changed: expected {expected_hash}, "
                f"found {actual_hash}"
            )

    return {
        "grid_summary_path": summary_path,
        "grid_summary": summary,
        "grid_source_path": source_path,
        "same_evaluations_path": same_path,
        "multi_evaluations_path": multi_path,
    }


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
    connection.execute(
        f"PRAGMA memory_limit={sql_literal(memory_limit)}"
    )
    connection.execute(
        f"PRAGMA temp_directory={sql_literal(temp_directory.as_posix())}"
    )
    connection.execute(
        f"""
        CREATE VIEW same_evaluations AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["same_evaluations_path"].as_posix())}
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW multi_evaluations AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["multi_evaluations_path"].as_posix())}
          )
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE selected_same_policy AS
        SELECT *,
               CASE selected_recovery_source
                 WHEN 'forward_extension_common_layer'
                   THEN first_extension_common_layer_date
                 WHEN 'deterministic_cross_layer_exact_date'
                   THEN first_original_common_any_layer_date
                 WHEN 'bounded_prior_common_layer_date'
                   THEN latest_prior_common_layer_date
                 ELSE NULL
               END::DATE AS prescribed_close_date
          FROM same_evaluations
         WHERE policy_id={sql_literal(SELECTED_SAME_POLICY_ID)}
           AND selected_recovery_source<>'unrecovered'
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE selected_multi_policy AS
        SELECT *,
               CASE selected_recovery_source
                 WHEN 'forward_extension_common_date'
                   THEN first_common_on_or_after_target
                 WHEN 'bounded_prior_common_date'
                   THEN last_common_before_target
                 ELSE NULL
               END::DATE AS prescribed_close_date
          FROM multi_evaluations
         WHERE policy_id={sql_literal(SELECTED_MULTI_POLICY_ID)}
           AND selected_recovery_source<>'unrecovered'
        """
    )
    return connection


def run_lock(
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
                "grid_summary_sha256":
                    sha256(inputs["grid_summary_path"]),
                "grid_source_sha256":
                    sha256(inputs["grid_source_path"]),
                "same_policy_id": SELECTED_SAME_POLICY_ID,
                "multi_policy_id": SELECTED_MULTI_POLICY_ID,
                "lock_rationale": LOCK_RATIONALE,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_noncomplete_policy_recovery_lock_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    same_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN selected_recovery_source=
                                  'forward_extension_common_layer'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_recovery_source=
                                  'deterministic_cross_layer_exact_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN selected_recovery_source=
                                  'bounded_prior_common_layer_date'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN is_current_control
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN NOT is_current_control
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN prescribed_close_date IS NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN prescribed_close_date>=earliest_expiration
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE
                     WHEN selected_recovery_source=
                              'forward_extension_common_layer'
                      AND (
                        prescribed_close_date<=target_exit_date
                        OR first_extension_common_layer_forward_days
                           NOT BETWEEN 11 AND 15
                      )
                     THEN 1 ELSE 0
                   END)::BIGINT,
               SUM(CASE
                     WHEN selected_recovery_source=
                              'deterministic_cross_layer_exact_date'
                      AND primary_reason<>
                          'common_date_exists_only_across_source_layers'
                     THEN 1 ELSE 0
                   END)::BIGINT,
               SUM(CASE
                     WHEN selected_recovery_source=
                              'bounded_prior_common_layer_date'
                     THEN 1 ELSE 0
                   END)::BIGINT
          FROM selected_same_policy
        """
    ).fetchone()

    multi_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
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
               SUM(CASE WHEN prescribed_close_date IS NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN prescribed_close_date>=earliest_expiration
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE
                     WHEN selected_recovery_source=
                              'forward_extension_common_date'
                      AND (
                        prescribed_close_date<=scheduled_target_exit_date
                        OR forward_days_to_common_close
                           NOT BETWEEN 11 AND 15
                      )
                     THEN 1 ELSE 0
                   END)::BIGINT,
               SUM(CASE
                     WHEN selected_recovery_source=
                              'bounded_prior_common_date'
                      AND (
                        prescribed_close_date>=scheduled_target_exit_date
                        OR prior_days_to_common_close>10
                        OR prior_holding_period_shortfall_fraction>0.40
                      )
                     THEN 1 ELSE 0
                   END)::BIGINT
          FROM selected_multi_policy
        """
    ).fetchone()

    overlap_count = int(
        connection.execute(
            """
            SELECT COUNT(*)
              FROM selected_same_policy s
              JOIN selected_multi_policy m USING (structure_id)
            """
        ).fetchone()[0]
    )

    candidate_path = (
        cache_root
        / "signalforge_selected_noncomplete_locked_recovery_candidates.parquet"
    )
    connection.execute(
        f"""
        COPY (
          SELECT
            'same_expiration' AS geometry,
            policy_id,
            structure_id,
            source_strategy_candidate_id,
            decision_date,
            decision_year,
            symbol,
            strategy,
            holding_period_days,
            is_current_control,
            primary_reason AS root_cause,
            selected_recovery_source,
            target_exit_date AS scheduled_target_exit_date,
            earliest_expiration,
            prescribed_close_date,
            date_diff(
                'day',
                target_exit_date,
                prescribed_close_date
            )::INTEGER AS signed_close_displacement_days,
            first_extension_common_layer_forward_days
                AS forward_displacement_days,
            prior_calendar_days,
            holding_period_shortfall_fraction
          FROM selected_same_policy
          UNION ALL BY NAME
          SELECT
            'multi_expiration' AS geometry,
            policy_id,
            structure_id,
            source_strategy_candidate_id,
            decision_date,
            decision_year,
            symbol,
            strategy,
            holding_period_days,
            is_current_control,
            recoverability_class AS root_cause,
            selected_recovery_source,
            scheduled_target_exit_date,
            earliest_expiration,
            prescribed_close_date,
            date_diff(
                'day',
                scheduled_target_exit_date,
                prescribed_close_date
            )::INTEGER AS signed_close_displacement_days,
            forward_days_to_common_close
                AS forward_displacement_days,
            prior_days_to_common_close AS prior_calendar_days,
            prior_holding_period_shortfall_fraction
                AS holding_period_shortfall_fraction
          FROM selected_multi_policy
          ORDER BY geometry,structure_id
        ) TO {sql_literal(candidate_path.as_posix())}
        (FORMAT PARQUET,COMPRESSION ZSTD)
        """
    )
    candidate_counts = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN geometry='same_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN geometry='multi_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN prescribed_close_date IS NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN prescribed_close_date>=earliest_expiration
                        THEN 1 ELSE 0 END)::BIGINT
          FROM read_parquet({sql_literal(candidate_path.as_posix())})
        """
    ).fetchone()

    checks = {
        "grid_summary_exact":
            sha256(inputs["grid_summary_path"])
            == EXPECTED_GRID_SUMMARY_SHA256,
        "grid_source_exact":
            sha256(inputs["grid_source_path"])
            == EXPECTED_GRID_SOURCE_SHA256,
        "same_recoverable_exact":
            int(same_counts[0]) == EXPECTED_SAME_RECOVERABLE,
        "same_ids_unique":
            int(same_counts[1]) == EXPECTED_SAME_RECOVERABLE,
        "same_forward_exact":
            int(same_counts[2]) == EXPECTED_SAME_FORWARD,
        "same_cross_layer_exact":
            int(same_counts[3]) == EXPECTED_SAME_CROSS_LAYER,
        "same_prior_exact":
            int(same_counts[4]) == EXPECTED_SAME_PRIOR,
        "same_candidate_type_counts_exact":
            int(same_counts[5]) == EXPECTED_SAME_CONTROLS
            and int(same_counts[6]) == EXPECTED_SAME_ALTERNATIVES,
        "same_prescribed_dates_complete":
            int(same_counts[7] or 0) == 0,
        "same_dates_before_expiration":
            int(same_counts[8] or 0) == 0,
        "same_forward_bounds_exact":
            int(same_counts[9] or 0) == 0,
        "same_cross_layer_root_cause_exact":
            int(same_counts[10] or 0) == 0,
        "same_prior_close_not_relaxed":
            int(same_counts[11] or 0) == 0,
        "multi_recoverable_exact":
            int(multi_counts[0]) == EXPECTED_MULTI_RECOVERABLE,
        "multi_ids_unique":
            int(multi_counts[1]) == EXPECTED_MULTI_RECOVERABLE,
        "multi_forward_exact":
            int(multi_counts[2]) == EXPECTED_MULTI_FORWARD,
        "multi_prior_exact":
            int(multi_counts[3]) == EXPECTED_MULTI_PRIOR,
        "multi_candidate_type_counts_exact":
            int(multi_counts[4]) == EXPECTED_MULTI_CONTROLS
            and int(multi_counts[5]) == EXPECTED_MULTI_ALTERNATIVES,
        "multi_prescribed_dates_complete":
            int(multi_counts[6] or 0) == 0,
        "multi_dates_before_expiration":
            int(multi_counts[7] or 0) == 0,
        "multi_forward_bounds_exact":
            int(multi_counts[8] or 0) == 0,
        "multi_prior_bounds_exact":
            int(multi_counts[9] or 0) == 0,
        "geometry_id_overlap_zero": overlap_count == 0,
        "candidate_rows_exact":
            int(candidate_counts[0]) == EXPECTED_COMBINED_RECOVERABLE,
        "candidate_ids_unique":
            int(candidate_counts[1]) == EXPECTED_COMBINED_RECOVERABLE,
        "candidate_geometry_counts_exact":
            int(candidate_counts[2]) == EXPECTED_SAME_RECOVERABLE
            and int(candidate_counts[3]) == EXPECTED_MULTI_RECOVERABLE,
        "candidate_dates_complete":
            int(candidate_counts[4] or 0) == 0,
        "candidate_dates_before_expiration":
            int(candidate_counts[5] or 0) == 0,
        "realized_outcomes_not_used": True,
        "economics_not_recomputed": True,
        "outcomes_not_rematerialized": True,
        "portfolio_replay_not_performed": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
    }
    blockers = [
        name for name, passed in checks.items()
        if not passed
    ]

    lock_path = (
        output_dir
        / "signalforge_selected_noncomplete_policy_recovery_lock.json"
    )
    lock = {
        "artifact_type":
            "signalforge_selected_noncomplete_policy_recovery_lock",
        "schema_version": SCHEMA_VERSION,
        "lock_state": "locked" if not blockers else "blocked",
        "same_expiration_policy": {
            "policy_id": SELECTED_SAME_POLICY_ID,
            "maximum_forward_calendar_days": 15,
            "allow_deterministic_cross_layer": True,
            "maximum_prior_calendar_days": 5,
            "maximum_holding_period_shortfall_fraction": 0.20,
            "recovery_precedence": [
                "forward_extension_common_layer",
                "deterministic_cross_layer_exact_date",
                "bounded_prior_common_layer_date",
                "unrecovered",
            ],
            "expected_recoverable_count":
                EXPECTED_SAME_RECOVERABLE,
            "rationale":
                LOCK_RATIONALE["same_expiration"],
        },
        "multi_expiration_policy": {
            "policy_id": SELECTED_MULTI_POLICY_ID,
            "maximum_forward_calendar_days": 15,
            "maximum_prior_calendar_days": 10,
            "maximum_holding_period_shortfall_fraction": 0.40,
            "recovery_precedence": [
                "forward_extension_common_date",
                "bounded_prior_common_date",
                "unrecovered",
            ],
            "expected_recoverable_count":
                EXPECTED_MULTI_RECOVERABLE,
            "rationale":
                LOCK_RATIONALE["multi_expiration"],
        },
        "selection_contract": {
            "realized_profitability_used": False,
            "historical_probability_used": False,
            "historical_expected_return_used": False,
            "candidate_type_used": False,
            "review_envelope_treated_as_approved_policy": False,
            "same_prior_close_lock_preserved": True,
            "multi_policy_selected_by_bounded_elbow": True,
        },
        "economic_preflight_authorized": not blockers,
        "outcome_rematerialization_authorized": False,
        "portfolio_replay_authorized": False,
        "expectancy_training_authorized": False,
        "canonical_mutation_policy": "none",
        "promotion_authorized": False,
    }
    write_json(lock_path, lock)

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_noncomplete_"
        "policy_recovery_lock_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_noncomplete_policy_recovery_lock_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "grid_summary_path":
                str(inputs["grid_summary_path"]),
            "grid_summary_sha256":
                sha256(inputs["grid_summary_path"]),
            "grid_source_path":
                str(inputs["grid_source_path"]),
            "grid_source_sha256":
                sha256(inputs["grid_source_path"]),
            "same_policy_evaluations_path":
                str(inputs["same_evaluations_path"]),
            "same_policy_evaluations_sha256":
                sha256(inputs["same_evaluations_path"]),
            "multi_policy_evaluations_path":
                str(inputs["multi_evaluations_path"]),
            "multi_policy_evaluations_sha256":
                sha256(inputs["multi_evaluations_path"]),
        },
        "lock": lock,
        "metrics": {
            "selected_winner_count": EXPECTED_SELECTED_WINNERS,
            "current_complete_winner_count":
                EXPECTED_CURRENT_COMPLETE_WINNERS,
            "current_noncomplete_winner_count":
                EXPECTED_NONCOMPLETE_WINNERS,
            "same_recoverable_count":
                EXPECTED_SAME_RECOVERABLE,
            "same_forward_count":
                EXPECTED_SAME_FORWARD,
            "same_cross_layer_count":
                EXPECTED_SAME_CROSS_LAYER,
            "same_prior_count":
                EXPECTED_SAME_PRIOR,
            "multi_recoverable_count":
                EXPECTED_MULTI_RECOVERABLE,
            "multi_forward_count":
                EXPECTED_MULTI_FORWARD,
            "multi_prior_count":
                EXPECTED_MULTI_PRIOR,
            "combined_recoverable_candidate_count":
                EXPECTED_COMBINED_RECOVERABLE,
            "remaining_noncomplete_count":
                EXPECTED_REMAINING_NONCOMPLETE,
            "potential_complete_winner_count_after_valid_economics":
                EXPECTED_POTENTIAL_COMPLETE,
            "potential_complete_winner_fraction_after_valid_economics":
                EXPECTED_POTENTIAL_COMPLETE
                / EXPECTED_SELECTED_WINNERS,
            "selected_recovery_fraction_of_noncomplete":
                EXPECTED_COMBINED_RECOVERABLE
                / EXPECTED_NONCOMPLETE_WINNERS,
            "selected_recovery_fraction_of_review_envelope":
                EXPECTED_COMBINED_RECOVERABLE
                / REVIEW_ENVELOPE_RECOVERABLE,
            "multi_selected_fraction_of_multi_review_envelope":
                EXPECTED_MULTI_RECOVERABLE
                / REVIEW_MULTI_ENVELOPE_RECOVERABLE,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "locked_recovery_candidates_path":
                str(candidate_path),
            "locked_recovery_candidates_sha256":
                sha256(candidate_path),
        },
        "paths": {
            "lock": str(lock_path),
            "summary": str(summary_path),
        },
        "assessment": {
            "policy_lock_complete": not blockers,
            "selected_recovery_economic_preflight_authorized":
                not blockers,
            "outcome_rematerialization_authorized": False,
            "complete_decision_stream_portfolio_claim_authorized":
                False,
            "observed_outcome_portfolio_replay_still_authorized":
                not blockers,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The lock selects 194 outcome-blind recovery candidates. "
                "The same-expiration policy adds deterministic provenance "
                "and the fully audited day-11-through-day-15 window while "
                "preserving the prior-close lock. The multi-expiration "
                "policy captures 42 of 43 broad-envelope cases at the "
                "15-day/10-day-40-percent elbow. Candidate economics have "
                "not yet been validated."
            ),
        },
        "recommended_next_action": (
            "run an economic preflight for exactly the 194 locked recovery "
            "candidates. Validate executable entry and exit economics, "
            "risk capital, date parity, provenance, and current-control "
            "parity before any outcome merge or portfolio replay."
            if not blockers
            else "resolve policy-lock blockers before economic preflight."
        ),
        "canonical_mutation_policy": "none",
        "policy_selected": not blockers,
        "economic_preflight_performed": False,
        "outcome_rematerialization_performed": False,
        "portfolio_replay_performed": False,
        "expectancy_trained": False,
        "training_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    connection.close()

    print("", flush=True)
    print(
        "--- selected noncomplete policy recovery lock compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"same_policy_id: {SELECTED_SAME_POLICY_ID}",
        flush=True,
    )
    print(
        f"same_recoverable_count: {EXPECTED_SAME_RECOVERABLE:,}",
        flush=True,
    )
    print(
        f"multi_policy_id: {SELECTED_MULTI_POLICY_ID}",
        flush=True,
    )
    print(
        f"multi_recoverable_count: {EXPECTED_MULTI_RECOVERABLE:,}",
        flush=True,
    )
    print(
        "combined_recoverable_candidate_count: "
        f"{EXPECTED_COMBINED_RECOVERABLE:,}",
        flush=True,
    )
    print(
        "potential_complete_winner_fraction_after_valid_economics: "
        f"{EXPECTED_POTENTIAL_COMPLETE / EXPECTED_SELECTED_WINNERS:.6f}",
        flush=True,
    )
    print(
        "selected_recovery_economic_preflight_authorized: "
        f"{summary['assessment']['selected_recovery_economic_preflight_authorized']}",
        flush=True,
    )
    print("outcome_rematerialization_authorized: False", flush=True)
    print("portfolio_replay_performed: False", flush=True)
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: "
        f"{summary['recommended_next_action']}",
        flush=True,
    )
    return summary
