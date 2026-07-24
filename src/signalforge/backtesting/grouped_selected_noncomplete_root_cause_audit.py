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
    "signalforge_grouped_selected_noncomplete_root_cause_audit.v1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_noncomplete_root_cause_audit"
)

EXPECTED_COVERAGE_SUMMARY_SHA256 = (
    "0058110de5533d2e06701cc10df1f2daea6b2ba499055b702ab35d6a6e2eb047"
)
EXPECTED_COVERAGE_SOURCE_SHA256 = (
    "db9f682c9f7c80bc598ddb48e69af1284b9865da72647f72d6c99f4563a6fb1d"
)
EXPECTED_RESIDUAL_SUMMARY_SHA256 = (
    "91b66cf7c2875966dd75168c2f695033003df95a76c72a3af85deaf56d3ce9ea"
)
EXPECTED_RESIDUAL_SOURCE_SHA256 = (
    "3af1cac9e5f82a9f7a5b84414728f400795040d523fd87c9ce52f7629f197860"
)
EXPECTED_MULTI_SUMMARY_SHA256 = (
    "6a516880eee87fcb9c253b21413c7c9bb64dc315c5bfce394424a09d3301d0e7"
)
EXPECTED_MULTI_SOURCE_SHA256 = (
    "36780350b92608f7f13536907bcf2ed5018da7f59f28bbef6684c31700c6f06c"
)

EXPECTED_SELECTED_WINNERS = 7_150
EXPECTED_NONCOMPLETE_WINNERS = 2_198
EXPECTED_SAME_EXPIRATION_NONCOMPLETE = 1_931
EXPECTED_MULTI_EXPIRATION_NONCOMPLETE = 267

SAME_EXPIRATION_REASON_VOCABULARY = (
    "held_contract_quote_history_ended_before_target",
    "asynchronous_leg_quotes_without_common_date",
    "valid_quote_discontinuity_inside_forward_window",
    "common_date_exists_only_across_source_layers",
    "recoverable_common_layer_date_days_11_15",
    "mixed_leg_quote_absence_causes",
)

MULTI_EXPIRATION_RECOVERABILITY_VOCABULARY = (
    "common_close_after_standard_forward_window",
    "other_prior_common_close_available",
)

POLICY_BRANCH_BY_SAME_REASON = {
    "recoverable_common_layer_date_days_11_15":
        "same_expiration_forward_extension_11_15_candidate",
    "common_date_exists_only_across_source_layers":
        "same_expiration_cross_layer_provenance_candidate",
    "held_contract_quote_history_ended_before_target":
        "same_expiration_history_ended_or_prior_close_beyond_lock",
    "asynchronous_leg_quotes_without_common_date":
        "same_expiration_asynchronous_quotes_no_common_date",
    "valid_quote_discontinuity_inside_forward_window":
        "same_expiration_quote_discontinuity",
    "mixed_leg_quote_absence_causes":
        "same_expiration_mixed_quote_absence",
}

POLICY_BRANCH_BY_MULTI_CLASS = {
    "common_close_after_standard_forward_window":
        "multi_expiration_forward_extension_beyond_10_candidate",
    "other_prior_common_close_available":
        "multi_expiration_prior_close_beyond_locked_caps",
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


def _latest_ready_summary(
    repo_root: Path,
    filename: str,
    expected_sha256: str,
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
            and sha256(path) == expected_sha256
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready pinned {filename} satisfied the root-cause contract."
    )


def _verify_source(path: Path, expected_sha256: str) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Required source is missing: {path}")
    actual = sha256(path)
    if actual != expected_sha256:
        raise ValueError(
            f"Installed source changed: {path}\n"
            f"Expected: {expected_sha256}\nActual:   {actual}"
        )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    coverage_path, coverage = _latest_ready_summary(
        repo_root,
        "signalforge_grouped_selected_outcome_coverage_preflight_summary.json",
        EXPECTED_COVERAGE_SUMMARY_SHA256,
        lambda value: (
            int((value.get("metrics") or {}).get("selected_winner_count") or 0)
            == EXPECTED_SELECTED_WINNERS
            and int(
                (value.get("metrics") or {}).get("noncomplete_outcome_count")
                or 0
            )
            == EXPECTED_NONCOMPLETE_WINNERS
            and bool(
                (value.get("assessment") or {}).get(
                    "observed_outcome_portfolio_replay_authorized"
                )
            )
        ),
    )
    residual_path, residual = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_residual_lifecycle_forensic_audit_summary.json",
        EXPECTED_RESIDUAL_SUMMARY_SHA256,
        lambda value: (
            int(
                (value.get("metrics") or {}).get(
                    "unique_classified_structure_id_count"
                )
                or 0
            )
            == 2_346_562
            and int(
                (value.get("metrics") or {}).get("unknown_reason_count")
                or 0
            )
            == 0
        ),
    )
    multi_path, multi = _latest_ready_summary(
        repo_root,
        "signalforge_multi_expiration_lifecycle_recoverability_audit_summary.json",
        EXPECTED_MULTI_SUMMARY_SHA256,
        lambda value: (
            int(
                (value.get("metrics") or {}).get(
                    "multi_expiration_structure_count"
                )
                or 0
            )
            == 1_087_756
            and int(
                (value.get("metrics") or {}).get(
                    "structures_with_unresolved_quote_identity_count"
                )
                or 0
            )
            == 0
        ),
    )

    coverage_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_outcome_coverage_preflight.py"
    )
    residual_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "all_structure_residual_lifecycle_forensic_audit.py"
    )
    multi_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "multi_expiration_lifecycle_recoverability_audit.py"
    )
    _verify_source(
        coverage_source,
        EXPECTED_COVERAGE_SOURCE_SHA256,
    )
    _verify_source(
        residual_source,
        EXPECTED_RESIDUAL_SOURCE_SHA256,
    )
    _verify_source(
        multi_source,
        EXPECTED_MULTI_SOURCE_SHA256,
    )

    coverage_inputs = coverage.get("inputs") or {}
    residual_cache = residual.get("cache") or {}
    multi_cache = multi.get("cache") or {}

    selected_path = Path(
        clean(coverage_inputs.get("selected_winners_path"))
    )
    selected_hash = clean(
        coverage_inputs.get("selected_winners_sha256")
    )
    outcome_glob = clean(
        coverage_inputs.get("outcome_parquet_glob")
    )
    residual_glob = clean(
        residual_cache.get("classification_parquet_glob")
    )
    multi_glob = clean(
        multi_cache.get("audit_parquet_glob")
    )

    if not selected_path.is_file():
        raise FileNotFoundError(
            f"Selected winner Parquet is missing: {selected_path}"
        )
    if not selected_hash or sha256(selected_path) != selected_hash:
        raise ValueError(
            "Selected winner Parquet does not match the coverage summary."
        )
    for label, value in (
        ("outcome_parquet_glob", outcome_glob),
        ("residual_classification_parquet_glob", residual_glob),
        ("multi_expiration_audit_parquet_glob", multi_glob),
    ):
        if not value:
            raise ValueError(f"Missing {label}")

    return {
        "coverage_summary_path": coverage_path,
        "coverage_summary": coverage,
        "residual_summary_path": residual_path,
        "residual_summary": residual,
        "multi_summary_path": multi_path,
        "multi_summary": multi,
        "coverage_source_path": coverage_source,
        "residual_source_path": residual_source,
        "multi_source_path": multi_source,
        "selected_winners_path": selected_path,
        "selected_winners_sha256": selected_hash,
        "outcome_parquet_glob": outcome_glob.replace("\\", "/"),
        "residual_classification_parquet_glob":
            residual_glob.replace("\\", "/"),
        "multi_expiration_audit_parquet_glob":
            multi_glob.replace("\\", "/"),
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
        f"""
        CREATE VIEW residual_classifications AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["residual_classification_parquet_glob"])},
               hive_partitioning=true
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW multi_expiration_audit AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["multi_expiration_audit_parquet_glob"])},
               hive_partitioning=true
          )
        """
    )
    connection.execute(
        """
        CREATE VIEW selected_noncomplete AS
        SELECT s.structure_id,
               s.source_strategy_candidate_id,
               s.decision_date,
               CAST(s.decision_year AS INTEGER) AS decision_year,
               s.symbol,
               s.strategy,
               s.holding_period_days,
               s.outcome_geometry_class,
               s.expectancy_status,
               s.expectancy_basis_level,
               s.historical_positive_outcome_probability,
               s.historical_expected_adjusted_return,
               o.is_current_control,
               o.data_state,
               o.outcome_label_source
          FROM selected_winners s
          JOIN outcome_rows o USING (structure_id)
         WHERE o.data_state<>'complete'
        """
    )
    connection.execute(
        """
        CREATE VIEW selected_same_root_causes AS
        SELECT n.*,
               r.primary_reason,
               r.reason_family,
               r.selected_leg_count,
               r.entry_calendar_dte,
               r.entry_max_relative_spread,
               r.entry_min_open_interest,
               r.entry_min_volume
          FROM selected_noncomplete n
          LEFT JOIN residual_classifications r USING (structure_id)
         WHERE n.outcome_geometry_class='same_expiration'
        """
    )
    connection.execute(
        """
        CREATE VIEW selected_multi_root_causes AS
        SELECT n.*,
               m.recoverability_class,
               m.lifecycle_requirement_class,
               m.forward_days_to_common_close,
               m.prior_days_to_common_close,
               m.prior_holding_period_shortfall_fraction,
               m.exact_target_common_date_flag,
               m.standard_coordinated_close_recoverable_flag,
               m.bounded_prior_close_candidate_flag
          FROM selected_noncomplete n
          LEFT JOIN multi_expiration_audit m USING (structure_id)
         WHERE n.outcome_geometry_class='multi_expiration'
        """
    )
    return connection


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [
        dict(zip(columns, row))
        for row in cursor.fetchall()
    ]


def run_audit(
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
                "coverage_summary_sha256":
                    sha256(inputs["coverage_summary_path"]),
                "residual_summary_sha256":
                    sha256(inputs["residual_summary_path"]),
                "multi_summary_sha256":
                    sha256(inputs["multi_summary_path"]),
                "selected_winners_sha256":
                    sha256(inputs["selected_winners_path"]),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_noncomplete_root_cause_cache"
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
          (SELECT COUNT(*) FROM selected_winners)::BIGINT,
          (SELECT COUNT(*) FROM selected_noncomplete)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM selected_noncomplete)::BIGINT,
          (SELECT COUNT(*) FROM selected_same_root_causes)::BIGINT,
          (SELECT COUNT(*) FROM selected_multi_root_causes)::BIGINT,
          (SELECT COUNT(*) FROM selected_same_root_causes
            WHERE primary_reason IS NULL)::BIGINT,
          (SELECT COUNT(*) FROM selected_multi_root_causes
            WHERE recoverability_class IS NULL)::BIGINT,
          (SELECT COUNT(*) FROM selected_same_root_causes
            WHERE primary_reason NOT IN (
              'held_contract_quote_history_ended_before_target',
              'asynchronous_leg_quotes_without_common_date',
              'valid_quote_discontinuity_inside_forward_window',
              'common_date_exists_only_across_source_layers',
              'recoverable_common_layer_date_days_11_15',
              'mixed_leg_quote_absence_causes'
            ))::BIGINT,
          (SELECT COUNT(*) FROM selected_multi_root_causes
            WHERE recoverability_class NOT IN (
              'common_close_after_standard_forward_window',
              'other_prior_common_close_available'
            ))::BIGINT
        """
    ).fetchone()

    same_reason_rows = _query_dicts(
        connection,
        """
        SELECT primary_reason,
               reason_family,
               COUNT(*)::BIGINT AS selected_noncomplete_count,
               SUM(CASE WHEN is_current_control
                        THEN 1 ELSE 0 END)::BIGINT
                   AS current_control_count,
               COUNT(*)-SUM(CASE WHEN is_current_control
                                 THEN 1 ELSE 0 END)::BIGINT
                   AS expanded_alternative_count,
               AVG(historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(historical_expected_adjusted_return)
                   AS average_historical_expected_return
          FROM selected_same_root_causes
         GROUP BY 1,2
         ORDER BY selected_noncomplete_count DESC,1
        """,
    )
    multi_class_rows = _query_dicts(
        connection,
        """
        SELECT recoverability_class,
               lifecycle_requirement_class,
               COUNT(*)::BIGINT AS selected_noncomplete_count,
               SUM(CASE WHEN is_current_control
                        THEN 1 ELSE 0 END)::BIGINT
                   AS current_control_count,
               COUNT(*)-SUM(CASE WHEN is_current_control
                                 THEN 1 ELSE 0 END)::BIGINT
                   AS expanded_alternative_count,
               AVG(forward_days_to_common_close)
                   AS average_forward_days_to_common_close,
               AVG(prior_days_to_common_close)
                   AS average_prior_days_to_common_close,
               AVG(prior_holding_period_shortfall_fraction)
                   AS average_prior_holding_period_shortfall_fraction,
               AVG(historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(historical_expected_adjusted_return)
                   AS average_historical_expected_return
          FROM selected_multi_root_causes
         GROUP BY 1,2
         ORDER BY selected_noncomplete_count DESC,1,2
        """,
    )

    branch_rows = []
    for row in same_reason_rows:
        branch_rows.append(
            {
                "geometry": "same_expiration",
                "root_cause": row["primary_reason"],
                "policy_branch":
                    POLICY_BRANCH_BY_SAME_REASON.get(
                        clean(row["primary_reason"]),
                        "unknown_same_expiration_branch",
                    ),
                "selected_noncomplete_count":
                    row["selected_noncomplete_count"],
                "current_control_count":
                    row["current_control_count"],
                "expanded_alternative_count":
                    row["expanded_alternative_count"],
            }
        )
    for row in multi_class_rows:
        branch_rows.append(
            {
                "geometry": "multi_expiration",
                "root_cause": row["recoverability_class"],
                "policy_branch":
                    POLICY_BRANCH_BY_MULTI_CLASS.get(
                        clean(row["recoverability_class"]),
                        "unknown_multi_expiration_branch",
                    ),
                "selected_noncomplete_count":
                    row["selected_noncomplete_count"],
                "current_control_count":
                    row["current_control_count"],
                "expanded_alternative_count":
                    row["expanded_alternative_count"],
            }
        )

    year_rows = _query_dicts(
        connection,
        """
        SELECT n.decision_year,
               n.outcome_geometry_class,
               CASE
                 WHEN n.outcome_geometry_class='same_expiration'
                   THEN r.primary_reason
                 ELSE m.recoverability_class
               END AS root_cause,
               COUNT(*)::BIGINT AS selected_noncomplete_count,
               AVG(n.historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(n.historical_expected_adjusted_return)
                   AS average_historical_expected_return
          FROM selected_noncomplete n
          LEFT JOIN residual_classifications r
            ON n.structure_id=r.structure_id
           AND n.outcome_geometry_class='same_expiration'
          LEFT JOIN multi_expiration_audit m
            ON n.structure_id=m.structure_id
           AND n.outcome_geometry_class='multi_expiration'
         GROUP BY 1,2,3
         ORDER BY 1,2,4 DESC,3
        """,
    )
    strategy_rows = _query_dicts(
        connection,
        """
        SELECT n.strategy,
               n.holding_period_days,
               n.outcome_geometry_class,
               CASE
                 WHEN n.outcome_geometry_class='same_expiration'
                   THEN r.primary_reason
                 ELSE m.recoverability_class
               END AS root_cause,
               COUNT(*)::BIGINT AS selected_noncomplete_count,
               AVG(n.historical_positive_outcome_probability)
                   AS average_historical_positive_probability,
               AVG(n.historical_expected_adjusted_return)
                   AS average_historical_expected_return
          FROM selected_noncomplete n
          LEFT JOIN residual_classifications r
            ON n.structure_id=r.structure_id
           AND n.outcome_geometry_class='same_expiration'
          LEFT JOIN multi_expiration_audit m
            ON n.structure_id=m.structure_id
           AND n.outcome_geometry_class='multi_expiration'
         GROUP BY 1,2,3,4
         ORDER BY selected_noncomplete_count DESC,1,2,3,4
        """,
    )
    symbol_rows = _query_dicts(
        connection,
        """
        SELECT n.symbol,
               n.outcome_geometry_class,
               CASE
                 WHEN n.outcome_geometry_class='same_expiration'
                   THEN r.primary_reason
                 ELSE m.recoverability_class
               END AS root_cause,
               COUNT(*)::BIGINT AS selected_noncomplete_count
          FROM selected_noncomplete n
          LEFT JOIN residual_classifications r
            ON n.structure_id=r.structure_id
           AND n.outcome_geometry_class='same_expiration'
          LEFT JOIN multi_expiration_audit m
            ON n.structure_id=m.structure_id
           AND n.outcome_geometry_class='multi_expiration'
         GROUP BY 1,2,3
         ORDER BY selected_noncomplete_count DESC,1,2,3
        """,
    )
    sample_rows = _query_dicts(
        connection,
        """
        SELECT n.structure_id,
               n.decision_date,
               n.symbol,
               n.strategy,
               n.holding_period_days,
               n.outcome_geometry_class,
               n.expectancy_status,
               n.historical_positive_outcome_probability,
               n.historical_expected_adjusted_return,
               n.is_current_control,
               n.data_state,
               CASE
                 WHEN n.outcome_geometry_class='same_expiration'
                   THEN r.primary_reason
                 ELSE m.recoverability_class
               END AS root_cause,
               r.reason_family,
               m.lifecycle_requirement_class,
               m.forward_days_to_common_close,
               m.prior_days_to_common_close,
               m.prior_holding_period_shortfall_fraction
          FROM selected_noncomplete n
          LEFT JOIN residual_classifications r
            ON n.structure_id=r.structure_id
           AND n.outcome_geometry_class='same_expiration'
          LEFT JOIN multi_expiration_audit m
            ON n.structure_id=m.structure_id
           AND n.outcome_geometry_class='multi_expiration'
         ORDER BY n.decision_date,n.symbol,n.structure_id
         LIMIT 500
        """,
    )

    same_reason_counts = {
        clean(row["primary_reason"]):
            int(row["selected_noncomplete_count"])
        for row in same_reason_rows
    }
    multi_class_counts = {
        clean(row["recoverability_class"]):
            int(row["selected_noncomplete_count"])
        for row in multi_class_rows
    }
    policy_boundary_candidate_count = sum(
        count
        for reason, count in same_reason_counts.items()
        if reason in {
            "recoverable_common_layer_date_days_11_15",
            "common_date_exists_only_across_source_layers",
        }
    ) + sum(multi_class_counts.values())
    quote_alignment_or_history_count = (
        EXPECTED_NONCOMPLETE_WINNERS
        - policy_boundary_candidate_count
    )

    checks = {
        "selected_winners_exact":
            int(counts[0]) == EXPECTED_SELECTED_WINNERS,
        "selected_noncomplete_exact":
            int(counts[1]) == EXPECTED_NONCOMPLETE_WINNERS,
        "selected_noncomplete_ids_unique":
            int(counts[2]) == EXPECTED_NONCOMPLETE_WINNERS,
        "same_expiration_noncomplete_exact":
            int(counts[3])
            == EXPECTED_SAME_EXPIRATION_NONCOMPLETE,
        "multi_expiration_noncomplete_exact":
            int(counts[4])
            == EXPECTED_MULTI_EXPIRATION_NONCOMPLETE,
        "same_expiration_classification_join_complete":
            int(counts[5] or 0) == 0,
        "multi_expiration_classification_join_complete":
            int(counts[6] or 0) == 0,
        "same_expiration_reason_vocabulary_exact":
            int(counts[7] or 0) == 0,
        "multi_expiration_recoverability_vocabulary_exact":
            int(counts[8] or 0) == 0,
        "same_reason_counts_reconcile":
            sum(same_reason_counts.values())
            == EXPECTED_SAME_EXPIRATION_NONCOMPLETE,
        "multi_class_counts_reconcile":
            sum(multi_class_counts.values())
            == EXPECTED_MULTI_EXPIRATION_NONCOMPLETE,
        "portfolio_replay_not_performed": True,
        "economics_not_rematerialized": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
    }
    blockers = [
        name for name, passed in checks.items()
        if not passed
    ]

    paths = {
        "same_root_causes":
            output_dir
            / "signalforge_selected_same_expiration_noncomplete_root_causes.csv",
        "multi_recoverability":
            output_dir
            / "signalforge_selected_multi_expiration_noncomplete_recoverability.csv",
        "policy_branches":
            output_dir
            / "signalforge_selected_noncomplete_policy_branch_counts.csv",
        "by_year":
            output_dir
            / "signalforge_selected_noncomplete_root_causes_by_year.csv",
        "by_strategy":
            output_dir
            / "signalforge_selected_noncomplete_root_causes_by_strategy.csv",
        "by_symbol":
            output_dir
            / "signalforge_selected_noncomplete_root_causes_by_symbol.csv",
        "samples":
            output_dir
            / "signalforge_selected_noncomplete_root_cause_samples.csv",
    }
    write_csv(paths["same_root_causes"], same_reason_rows)
    write_csv(paths["multi_recoverability"], multi_class_rows)
    write_csv(paths["policy_branches"], branch_rows)
    write_csv(paths["by_year"], year_rows)
    write_csv(paths["by_strategy"], strategy_rows)
    write_csv(paths["by_symbol"], symbol_rows)
    write_csv(paths["samples"], sample_rows)

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_noncomplete_"
        "root_cause_audit_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_noncomplete_root_cause_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "coverage_summary_path":
                str(inputs["coverage_summary_path"]),
            "coverage_summary_sha256":
                sha256(inputs["coverage_summary_path"]),
            "residual_summary_path":
                str(inputs["residual_summary_path"]),
            "residual_summary_sha256":
                sha256(inputs["residual_summary_path"]),
            "multi_summary_path":
                str(inputs["multi_summary_path"]),
            "multi_summary_sha256":
                sha256(inputs["multi_summary_path"]),
            "selected_winners_path":
                str(inputs["selected_winners_path"]),
            "selected_winners_sha256":
                sha256(inputs["selected_winners_path"]),
            "outcome_parquet_glob":
                inputs["outcome_parquet_glob"],
            "residual_classification_parquet_glob":
                inputs[
                    "residual_classification_parquet_glob"
                ],
            "multi_expiration_audit_parquet_glob":
                inputs[
                    "multi_expiration_audit_parquet_glob"
                ],
        },
        "metrics": {
            "selected_winner_count":
                EXPECTED_SELECTED_WINNERS,
            "selected_noncomplete_count":
                EXPECTED_NONCOMPLETE_WINNERS,
            "selected_noncomplete_fraction":
                EXPECTED_NONCOMPLETE_WINNERS
                / EXPECTED_SELECTED_WINNERS,
            "same_expiration_noncomplete_count":
                EXPECTED_SAME_EXPIRATION_NONCOMPLETE,
            "multi_expiration_noncomplete_count":
                EXPECTED_MULTI_EXPIRATION_NONCOMPLETE,
            "same_expiration_reason_counts":
                same_reason_counts,
            "multi_expiration_recoverability_counts":
                multi_class_counts,
            "policy_boundary_candidate_count":
                policy_boundary_candidate_count,
            "quote_alignment_or_history_count":
                quote_alignment_or_history_count,
        },
        "classification_contract": {
            "same_expiration_reason_vocabulary":
                list(SAME_EXPIRATION_REASON_VOCABULARY),
            "multi_expiration_recoverability_vocabulary":
                list(
                    MULTI_EXPIRATION_RECOVERABILITY_VOCABULARY
                ),
            "policy_branch_by_same_reason":
                POLICY_BRANCH_BY_SAME_REASON,
            "policy_branch_by_multi_class":
                POLICY_BRANCH_BY_MULTI_CLASS,
            "classification_is_outcome_blind": True,
            "future_profitability_used": False,
            "recovery_policy_selected": False,
            "economics_recomputed": False,
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "assessment": {
            "root_cause_attribution_complete":
                not blockers,
            "selected_noncomplete_policy_recovery_audit_authorized":
                not blockers,
            "observed_outcome_portfolio_replay_still_authorized":
                not blockers,
            "complete_decision_stream_portfolio_claim_authorized":
                False,
            "expectancy_training_authorized": False,
            "interpretation": (
                "Every selected noncomplete outcome is attributed to a "
                "previously audited lifecycle or recoverability class. "
                "The audit distinguishes bounded policy-boundary candidates "
                "from quote-history, quote-alignment and discontinuity "
                "states without using realized profitability."
            ),
        },
        "recommended_next_action": (
            "run a shadow selected-noncomplete policy recovery grid: "
            "same-expiration forward days 11-15, deterministic same-expiration "
            "cross-layer provenance, and prespecified prior-close sensitivity; "
            "plus multi-expiration after-forward and broader-prior sensitivity. "
            "Do not merge recovered economics or run a complete-stream "
            "portfolio claim until the policy grid is reviewed and locked."
            if not blockers
            else "resolve root-cause attribution blockers before any recovery or portfolio expansion."
        ),
        "canonical_mutation_policy": "none",
        "portfolio_replay_performed": False,
        "outcome_rematerialization_performed": False,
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
        "--- selected noncomplete root-cause audit compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"selected_noncomplete_count: "
        f"{EXPECTED_NONCOMPLETE_WINNERS:,}",
        flush=True,
    )
    print(
        f"same_expiration_noncomplete_count: "
        f"{EXPECTED_SAME_EXPIRATION_NONCOMPLETE:,}",
        flush=True,
    )
    print(
        f"multi_expiration_noncomplete_count: "
        f"{EXPECTED_MULTI_EXPIRATION_NONCOMPLETE:,}",
        flush=True,
    )
    print(
        "policy_boundary_candidate_count: "
        f"{policy_boundary_candidate_count:,}",
        flush=True,
    )
    print(
        "quote_alignment_or_history_count: "
        f"{quote_alignment_or_history_count:,}",
        flush=True,
    )
    print(
        "selected_noncomplete_policy_recovery_audit_authorized: "
        f"{summary['assessment']['selected_noncomplete_policy_recovery_audit_authorized']}",
        flush=True,
    )
    print("portfolio_replay_performed: False", flush=True)
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: "
        f"{summary['recommended_next_action']}",
        flush=True,
    )
    return summary
