from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SCHEMA_VERSION = (
    "signalforge_grouped_selected_outcome_coverage_preflight.v1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_outcome_coverage_preflight"
)

EXPECTED_SELECTION_SUMMARY_SHA256 = (
    "075835a61b2b2239f2c779226dc057e7c4cf30376c0d5204dfe6b9b9febcb16b"
)
EXPECTED_SELECTION_SOURCE_SHA256 = (
    "d08b58e3b0cd0a3d6f2c45a7f06c6a5ccef2cc93fa4aa9907daf45541a130dbe"
)

EXPECTED_WINNERS = 7_150
EXPECTED_SCORED_WINNERS = 7_106
EXPECTED_INSUFFICIENT_WINNERS = 44
EXPECTED_SAME_EXPIRATION_WINNERS = 5_906
EXPECTED_MULTI_EXPIRATION_WINNERS = 1_244

EXPECTED_COMPLETE_WINNERS = 4_952
EXPECTED_NONCOMPLETE_WINNERS = 2_198
EXPECTED_COMPLETE_SAME_EXPIRATION = 3_975
EXPECTED_COMPLETE_MULTI_EXPIRATION = 977

MINIMUM_COMPLETE_WINNERS_FOR_OBSERVED_REPLAY = 4_000

SELECTION_STATUS_VOCABULARY = (
    "scored_walk_forward",
    "unscored_insufficient_prior_history",
)

CENSORING_POLICY = {
    "all_selected_winners_retained_in_decision_stream": True,
    "complete_outcomes_used_for_realized_pnl": True,
    "noncomplete_outcomes_assigned_zero_pnl": False,
    "noncomplete_winners_replaced_by_lower_ranked_candidates": False,
    "future_outcome_availability_used_during_selection": False,
    "capital_reallocated_after_observing_missing_outcome": False,
    "noncomplete_rows_retained_with_explicit_skip_reason": True,
    "portfolio_results_must_report_observed_outcome_coverage": True,
    "portfolio_results_interpreted_as_observed_outcome_subset": True,
    "raw_probability_allowed_for_position_sizing": False,
    "rank_order_allowed_for_candidate_selection": True,
    "fixed_prespecified_risk_sizing_required": True,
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
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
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
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def probability_bucket_sql(alias: str = "s") -> str:
    column = f"{alias}.historical_positive_outcome_probability"
    return f"""
        CASE
          WHEN {column} IS NULL THEN 'unscored'
          WHEN {column}<0.50 THEN '00_lt_50pct'
          WHEN {column}<0.60 THEN '01_50_60pct'
          WHEN {column}<0.70 THEN '02_60_70pct'
          WHEN {column}<0.80 THEN '03_70_80pct'
          WHEN {column}<0.90 THEN '04_80_90pct'
          ELSE '05_90_100pct'
        END
    """


def _latest_ready_selection_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_all_structure_grouped_ranked_"
        "selection_replay_summary.json"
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
            and int(metrics.get("selected_winner_count") or 0)
            == EXPECTED_WINNERS
            and int(metrics.get("symbol_date_group_count") or 0)
            == EXPECTED_WINNERS
            and int(metrics.get("selected_scored_count") or 0)
            == EXPECTED_SCORED_WINNERS
            and int(
                metrics.get("selected_insufficient_history_count")
                or 0
            )
            == EXPECTED_INSUFFICIENT_WINNERS
            and int(metrics.get("selected_same_expiration_count") or 0)
            == EXPECTED_SAME_EXPIRATION_WINNERS
            and int(metrics.get("selected_multi_expiration_count") or 0)
            == EXPECTED_MULTI_EXPIRATION_WINNERS
            and bool(assessment.get("portfolio_replay_authorized"))
            and not bool(
                assessment.get("expectancy_model_training_authorized")
            )
            and clean(value.get("canonical_mutation_policy")) == "none"
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfied the coverage-preflight contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_ready_selection_summary(repo_root)
    actual_summary_hash = sha256(summary_path)
    if actual_summary_hash != EXPECTED_SELECTION_SUMMARY_SHA256:
        raise ValueError(
            "Selection summary changed: "
            f"expected {EXPECTED_SELECTION_SUMMARY_SHA256}, "
            f"found {actual_summary_hash}"
        )

    source_path = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_grouped_ranked_selection_replay.py"
    )
    if not source_path.is_file():
        raise FileNotFoundError(
            f"Grouped selection source is missing: {source_path}"
        )
    actual_source_hash = sha256(source_path)
    if actual_source_hash != EXPECTED_SELECTION_SOURCE_SHA256:
        raise ValueError(
            "Grouped selection source changed: "
            f"expected {EXPECTED_SELECTION_SOURCE_SHA256}, "
            f"found {actual_source_hash}"
        )

    cache = summary.get("cache") or {}
    inputs = summary.get("inputs") or {}
    selected_path = Path(clean(cache.get("selected_winners_path")))
    selected_hash = clean(cache.get("selected_winners_sha256"))
    outcome_glob = clean(inputs.get("outcome_parquet_glob"))
    if not selected_path.is_file():
        raise FileNotFoundError(
            f"Selected-winner Parquet is missing: {selected_path}"
        )
    if not selected_hash or sha256(selected_path) != selected_hash:
        raise ValueError(
            "Selected-winner Parquet does not match its summary hash."
        )
    if not outcome_glob:
        raise ValueError(
            "Selection summary did not provide outcome_parquet_glob."
        )

    return {
        "selection_summary_path": summary_path,
        "selection_summary": summary,
        "selection_source_path": source_path,
        "selected_winners_path": selected_path,
        "selected_winners_sha256": selected_hash,
        "outcome_parquet_glob": outcome_glob.replace("\\", "/"),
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
        CREATE VIEW selected_winners AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["selected_winners_path"].as_posix())}
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW outcome_rows AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["outcome_parquet_glob"])},
               hive_partitioning=true
          )
        """
    )
    connection.execute(
        """
        CREATE VIEW selected_evaluation AS
        SELECT s.*,
               o.is_current_control,
               o.data_state,
               o.outcome_label_source,
               o.selected_exit_date,
               o.entry_net_executable_debit,
               o.exit_strategy_executable_value,
               o.round_trip_fees_per_contract_dollars,
               o.net_pnl_per_contract_dollars,
               o.executable_risk_capital_per_contract_dollars,
               o.net_executable_adjusted_return,
               CASE
                 WHEN o.data_state='complete'
                  AND o.net_pnl_per_contract_dollars>0
                   THEN 1
                 WHEN o.data_state='complete'
                   THEN 0
                 ELSE NULL
               END::INTEGER AS realized_positive_outcome,
               CASE
                 WHEN o.data_state='complete'
                   THEN 'replay_usable_complete_outcome'
                 ELSE 'replay_skipped_noncomplete_'||o.data_state
               END AS observed_replay_state
          FROM selected_winners s
          LEFT JOIN outcome_rows o USING (structure_id)
        """
    )
    return connection


def _query_dicts(
    connection: Any,
    sql: str,
) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [
        dict(zip(columns, row))
        for row in cursor.fetchall()
    ]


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
    output_dir.mkdir(parents=True, exist_ok=True)

    inputs = discover_inputs(repo_root)
    cache_key = hashlib.sha256(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "selection_summary_sha256":
                    sha256(inputs["selection_summary_path"]),
                "selection_source_sha256":
                    sha256(inputs["selection_source_path"]),
                "selected_winners_sha256":
                    sha256(inputs["selected_winners_path"]),
                "censoring_policy": CENSORING_POLICY,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_outcome_coverage_preflight_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    counts = connection.execute(
        """
        SELECT
          COUNT(*)::BIGINT,
          COUNT(DISTINCT structure_id)::BIGINT,
          COUNT(DISTINCT (decision_date,symbol))::BIGINT,
          SUM(CASE WHEN data_state IS NULL THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN expectancy_status='scored_walk_forward'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN expectancy_status=
                            'unscored_insufficient_prior_history'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN outcome_geometry_class='same_expiration'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN outcome_geometry_class='multi_expiration'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state<>'complete'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete'
                        AND outcome_geometry_class='same_expiration'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete'
                        AND outcome_geometry_class='multi_expiration'
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN data_state='complete' AND (
                        selected_exit_date IS NULL
                        OR entry_net_executable_debit IS NULL
                        OR exit_strategy_executable_value IS NULL
                        OR round_trip_fees_per_contract_dollars IS NULL
                        OR net_pnl_per_contract_dollars IS NULL
                        OR executable_risk_capital_per_contract_dollars
                           IS NULL
                        OR executable_risk_capital_per_contract_dollars<=0
                        OR net_executable_adjusted_return IS NULL
                        OR NOT isfinite(net_pnl_per_contract_dollars)
                        OR NOT isfinite(
                            executable_risk_capital_per_contract_dollars
                        )
                        OR NOT isfinite(net_executable_adjusted_return)
                   )
                   THEN 1 ELSE 0 END)::BIGINT,
          SUM(CASE WHEN expectancy_status IS NULL
                        OR expectancy_status NOT IN (
                            'scored_walk_forward',
                            'unscored_insufficient_prior_history'
                        )
                   THEN 1 ELSE 0 END)::BIGINT
          FROM selected_evaluation
        """
    ).fetchone()

    state_rows = _query_dicts(
        connection,
        """
        SELECT outcome_geometry_class,
               expectancy_status,
               data_state,
               observed_replay_state,
               COUNT(*)::BIGINT AS selected_winner_count,
               AVG(historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN realized_positive_outcome END
               ) AS realized_positive_outcome_fraction,
               AVG(
                   CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END
               ) AS average_realized_adjusted_return
          FROM selected_evaluation
         GROUP BY 1,2,3,4
         ORDER BY 1,2,3,4
        """,
    )
    year_rows = _query_dicts(
        connection,
        """
        SELECT decision_year,
               outcome_geometry_class,
               expectancy_status,
               COUNT(*)::BIGINT AS selected_winner_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state<>'complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS noncomplete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*)
                   AS complete_outcome_fraction,
               AVG(historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(CASE WHEN data_state='complete'
                        THEN realized_positive_outcome END)
                   AS realized_positive_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_realized_adjusted_return
          FROM selected_evaluation
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    strategy_rows = _query_dicts(
        connection,
        """
        SELECT strategy,
               holding_period_days,
               outcome_geometry_class,
               expectancy_status,
               COUNT(*)::BIGINT AS selected_winner_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*)
                   AS complete_outcome_fraction,
               AVG(historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(CASE WHEN data_state='complete'
                        THEN realized_positive_outcome END)
                   AS realized_positive_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_realized_adjusted_return
          FROM selected_evaluation
         GROUP BY 1,2,3,4
         ORDER BY selected_winner_count DESC,1,2,3,4
        """,
    )
    probability_rows = _query_dicts(
        connection,
        f"""
        SELECT {probability_bucket_sql("s")}
                   AS historical_probability_bucket,
               s.outcome_geometry_class,
               s.expectancy_status,
               COUNT(*)::BIGINT AS selected_winner_count,
               SUM(CASE WHEN s.data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN s.data_state='complete'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*)
                   AS complete_outcome_fraction,
               AVG(s.historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(CASE WHEN s.data_state='complete'
                        THEN s.realized_positive_outcome END)
                   AS realized_positive_outcome_fraction,
               AVG(CASE WHEN s.data_state='complete'
                        THEN s.net_executable_adjusted_return END)
                   AS average_realized_adjusted_return
          FROM selected_evaluation s
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    candidate_type_rows = _query_dicts(
        connection,
        """
        SELECT CASE WHEN is_current_control
                    THEN 'current_control'
                    ELSE 'expanded_alternative'
               END AS candidate_type,
               outcome_geometry_class,
               expectancy_status,
               COUNT(*)::BIGINT AS selected_winner_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS complete_outcome_count,
               SUM(CASE WHEN data_state='complete'
                        THEN 1 ELSE 0 END)*1.0/COUNT(*)
                   AS complete_outcome_fraction,
               AVG(historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(CASE WHEN data_state='complete'
                        THEN realized_positive_outcome END)
                   AS realized_positive_outcome_fraction,
               AVG(CASE WHEN data_state='complete'
                        THEN net_executable_adjusted_return END)
                   AS average_realized_adjusted_return
          FROM selected_evaluation
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )

    complete_count = int(counts[8])
    noncomplete_count = int(counts[9])
    complete_fraction = complete_count / int(counts[0])

    warnings: list[str] = []
    if complete_fraction < 0.80:
        warnings.append(
            "Fewer than 80% of selected winners have complete realized "
            "outcomes. Portfolio performance must be labeled as an "
            "observed-outcome subset rather than a complete decision-stream "
            "backtest."
        )
    warnings.append(
        "Historical positive-outcome probabilities are suitable for ordinal "
        "ranking here but are not authorized as direct position-sizing "
        "probabilities; selected probabilities materially exceed realized "
        "positive-outcome rates in the replay reports."
    )
    warnings.append(
        "Noncomplete selected winners must remain in the decision stream with "
        "explicit skip reasons. They cannot be assigned zero P&L or replaced "
        "after observing future outcome availability."
    )

    checks = {
        "selected_rows_exact":
            int(counts[0]) == EXPECTED_WINNERS,
        "selected_ids_unique":
            int(counts[1]) == EXPECTED_WINNERS,
        "selected_symbol_date_unique":
            int(counts[2]) == EXPECTED_WINNERS,
        "outcome_join_complete":
            int(counts[3] or 0) == 0,
        "selected_scored_exact":
            int(counts[4]) == EXPECTED_SCORED_WINNERS,
        "selected_insufficient_exact":
            int(counts[5]) == EXPECTED_INSUFFICIENT_WINNERS,
        "selected_same_expiration_exact":
            int(counts[6]) == EXPECTED_SAME_EXPIRATION_WINNERS,
        "selected_multi_expiration_exact":
            int(counts[7]) == EXPECTED_MULTI_EXPIRATION_WINNERS,
        "complete_winners_exact":
            complete_count == EXPECTED_COMPLETE_WINNERS,
        "noncomplete_winners_exact":
            noncomplete_count == EXPECTED_NONCOMPLETE_WINNERS,
        "complete_same_expiration_exact":
            int(counts[10]) == EXPECTED_COMPLETE_SAME_EXPIRATION,
        "complete_multi_expiration_exact":
            int(counts[11]) == EXPECTED_COMPLETE_MULTI_EXPIRATION,
        "complete_economics_valid":
            int(counts[12] or 0) == 0,
        "selection_status_vocabulary_exact":
            int(counts[13] or 0) == 0,
        "observed_replay_sample_sufficient":
            complete_count >= MINIMUM_COMPLETE_WINNERS_FOR_OBSERVED_REPLAY,
        "noncomplete_zero_pnl_prohibited":
            not CENSORING_POLICY[
                "noncomplete_outcomes_assigned_zero_pnl"
            ],
        "lower_rank_backfill_prohibited":
            not CENSORING_POLICY[
                "noncomplete_winners_replaced_by_lower_ranked_candidates"
            ],
        "raw_probability_sizing_prohibited":
            not CENSORING_POLICY[
                "raw_probability_allowed_for_position_sizing"
            ],
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [
        name for name, passed in checks.items()
        if not passed
    ]

    paths = {
        "state_counts":
            output_dir
            / "signalforge_selected_winner_outcome_state_counts.csv",
        "by_year":
            output_dir
            / "signalforge_selected_winner_outcome_coverage_by_year.csv",
        "by_strategy":
            output_dir
            / "signalforge_selected_winner_outcome_coverage_by_strategy.csv",
        "by_probability":
            output_dir
            / "signalforge_selected_winner_outcome_coverage_by_probability.csv",
        "by_candidate_type":
            output_dir
            / "signalforge_selected_winner_outcome_coverage_by_candidate_type.csv",
        "policy_lock":
            output_dir
            / "signalforge_selected_winner_censoring_policy_lock.json",
    }
    write_csv(paths["state_counts"], state_rows)
    write_csv(paths["by_year"], year_rows)
    write_csv(paths["by_strategy"], strategy_rows)
    write_csv(paths["by_probability"], probability_rows)
    write_csv(paths["by_candidate_type"], candidate_type_rows)
    write_json(
        paths["policy_lock"],
        {
            "artifact_type":
                "signalforge_selected_winner_censoring_policy_lock",
            "schema_version": SCHEMA_VERSION,
            "lock_state": "locked" if not blockers else "blocked",
            "policy": CENSORING_POLICY,
            "complete_outcome_definition":
                "data_state_equals_complete_with_valid_economics",
            "noncomplete_replay_action":
                "retain_decision_and_record_explicit_skip_reason",
            "selection_backfill_action": "none",
            "portfolio_sizing_basis":
                "fixed_prespecified_risk_capital_not_raw_probability",
            "canonical_mutation_policy": "none",
            "expectancy_training_authorized": False,
            "promotion_authorized": False,
        },
    )

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_outcome_"
        "coverage_preflight_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_outcome_coverage_preflight_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checks": checks,
        "inputs": {
            "selection_summary_path":
                str(inputs["selection_summary_path"]),
            "selection_summary_sha256":
                sha256(inputs["selection_summary_path"]),
            "selection_source_path":
                str(inputs["selection_source_path"]),
            "selection_source_sha256":
                sha256(inputs["selection_source_path"]),
            "selected_winners_path":
                str(inputs["selected_winners_path"]),
            "selected_winners_sha256":
                sha256(inputs["selected_winners_path"]),
            "outcome_parquet_glob":
                inputs["outcome_parquet_glob"],
        },
        "metrics": {
            "selected_winner_count": int(counts[0]),
            "complete_outcome_count": complete_count,
            "noncomplete_outcome_count": noncomplete_count,
            "complete_outcome_fraction": complete_fraction,
            "same_expiration_complete_count": int(counts[10]),
            "same_expiration_complete_fraction":
                int(counts[10]) / EXPECTED_SAME_EXPIRATION_WINNERS,
            "multi_expiration_complete_count": int(counts[11]),
            "multi_expiration_complete_fraction":
                int(counts[11]) / EXPECTED_MULTI_EXPIRATION_WINNERS,
            "observed_replay_sample_count": complete_count,
            "observed_replay_skipped_count": noncomplete_count,
        },
        "censoring_policy": CENSORING_POLICY,
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "assessment": {
            "observed_outcome_portfolio_replay_authorized":
                not blockers,
            "complete_decision_stream_portfolio_claim_authorized":
                False,
            "probability_scaled_position_sizing_authorized":
                False,
            "rank_only_candidate_selection_authorized":
                not blockers,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The grouped winner stream is internally valid and has a "
                "sufficient observed-outcome cohort for a bounded portfolio "
                "replay. Because 2,198 selected decisions lack complete "
                "realized outcomes, the next replay must retain those "
                "decisions as explicit skips, must not backfill lower-ranked "
                "candidates, and must report performance as an "
                "observed-outcome subset."
            ),
        },
        "recommended_next_action": (
            "run a rank-only observed-outcome portfolio replay over the "
            "4,952 complete winners using fixed prespecified risk sizing. "
            "Retain the other 2,198 selected decisions as explicit skips, "
            "do not reallocate their capital after observing missingness, "
            "and report coverage alongside every portfolio metric."
            if not blockers
            else "resolve selected-winner outcome coverage blockers before portfolio replay."
        ),
        "canonical_mutation_policy": "none",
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
        "--- selected-winner outcome coverage preflight compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"selected_winner_count: {int(counts[0]):,}",
        flush=True,
    )
    print(
        f"complete_outcome_count: {complete_count:,}",
        flush=True,
    )
    print(
        f"noncomplete_outcome_count: {noncomplete_count:,}",
        flush=True,
    )
    print(
        f"complete_outcome_fraction: {complete_fraction:.6f}",
        flush=True,
    )
    print(
        "observed_outcome_portfolio_replay_authorized: "
        f"{summary['assessment']['observed_outcome_portfolio_replay_authorized']}",
        flush=True,
    )
    print(
        "probability_scaled_position_sizing_authorized: False",
        flush=True,
    )
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
