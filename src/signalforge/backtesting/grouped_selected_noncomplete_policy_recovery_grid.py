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
    "signalforge_grouped_selected_noncomplete_policy_recovery_grid.v1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_noncomplete_policy_recovery_grid"
)

EXPECTED_ROOT_CAUSE_SUMMARY_SHA256 = (
    "abba55bcba8219e56e4ea443abc31d87bbe5849a4a5c57b77e0201ab3514065a"
)
EXPECTED_ROOT_CAUSE_SOURCE_SHA256 = (
    "2ba9aba40c267eec7e67cfe3d98e4747a50ae7ce290e839764cb9d90599fed47"
)
EXPECTED_PRIOR_SUMMARY_SHA256 = (
    "426073a278782469506050695276d2d7913840038d90931963a94cdac8f3740f"
)
EXPECTED_PRIOR_SOURCE_SHA256 = (
    "e404af18d3bfab6e80c4a9c8bf9eb1b90e2b07e7c49ef3551819e4dc6307467c"
)
EXPECTED_MULTI_SUMMARY_SHA256 = (
    "6a516880eee87fcb9c253b21413c7c9bb64dc315c5bfce394424a09d3301d0e7"
)
EXPECTED_MULTI_SOURCE_SHA256 = (
    "36780350b92608f7f13536907bcf2ed5018da7f59f28bbef6684c31700c6f06c"
)

EXPECTED_SELECTED_WINNERS = 7_150
EXPECTED_NONCOMPLETE_WINNERS = 2_198
EXPECTED_SAME_NONCOMPLETE = 1_931
EXPECTED_MULTI_NONCOMPLETE = 267

SAME_FORWARD_CAPS = (10, 11, 12, 13, 14, 15)
SAME_CROSS_LAYER_FLAGS = (False, True)
SAME_PRIOR_CONFIGS = (
    (5, 0.20),
    (7, 0.30),
    (10, 0.40),
    (15, 0.50),
)

MULTI_FORWARD_CAPS = (10, 15, 20)
MULTI_PRIOR_CONFIGS = (
    (5, 0.20),
    (7, 0.30),
    (10, 0.40),
    (15, 0.50),
)

LOCKED_SAME_POLICY_ID = "same_f10_x0_p05_s2000"
REVIEW_SAME_ENVELOPE_POLICY_ID = "same_f15_x1_p15_s5000"
LOCKED_MULTI_POLICY_ID = "multi_f10_p05_s2000"
REVIEW_MULTI_ENVELOPE_POLICY_ID = "multi_f20_p15_s5000"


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


def same_policy_id(
    forward_cap: int,
    allow_cross_layer: bool,
    prior_days: int,
    shortfall: float,
) -> str:
    bps = int(round(shortfall * 10_000))
    return (
        f"same_f{int(forward_cap):02d}_"
        f"x{1 if allow_cross_layer else 0}_"
        f"p{int(prior_days):02d}_s{bps:04d}"
    )


def multi_policy_id(
    forward_cap: int,
    prior_days: int,
    shortfall: float,
) -> str:
    bps = int(round(shortfall * 10_000))
    return (
        f"multi_f{int(forward_cap):02d}_"
        f"p{int(prior_days):02d}_s{bps:04d}"
    )


def same_policy_grid() -> list[dict[str, Any]]:
    rows = []
    for forward_cap in SAME_FORWARD_CAPS:
        for allow_cross_layer in SAME_CROSS_LAYER_FLAGS:
            for prior_days, shortfall in SAME_PRIOR_CONFIGS:
                policy = same_policy_id(
                    forward_cap,
                    allow_cross_layer,
                    prior_days,
                    shortfall,
                )
                rows.append(
                    {
                        "policy_id": policy,
                        "maximum_forward_calendar_days":
                            int(forward_cap),
                        "allow_deterministic_cross_layer":
                            bool(allow_cross_layer),
                        "maximum_prior_calendar_days":
                            int(prior_days),
                        "maximum_holding_period_shortfall_fraction":
                            float(shortfall),
                        "is_locked_baseline":
                            policy == LOCKED_SAME_POLICY_ID,
                        "is_review_envelope":
                            policy
                            == REVIEW_SAME_ENVELOPE_POLICY_ID,
                    }
                )
    return rows


def multi_policy_grid() -> list[dict[str, Any]]:
    rows = []
    for forward_cap in MULTI_FORWARD_CAPS:
        for prior_days, shortfall in MULTI_PRIOR_CONFIGS:
            policy = multi_policy_id(
                forward_cap,
                prior_days,
                shortfall,
            )
            rows.append(
                {
                    "policy_id": policy,
                    "maximum_forward_calendar_days":
                        int(forward_cap),
                    "maximum_prior_calendar_days":
                        int(prior_days),
                    "maximum_holding_period_shortfall_fraction":
                        float(shortfall),
                    "is_locked_baseline":
                        policy == LOCKED_MULTI_POLICY_ID,
                    "is_review_envelope":
                        policy
                        == REVIEW_MULTI_ENVELOPE_POLICY_ID,
                }
            )
    return rows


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
        f"No ready pinned {filename} satisfied the recovery-grid contract."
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
    root_path, root = _latest_ready_summary(
        repo_root,
        "signalforge_grouped_selected_noncomplete_root_cause_audit_summary.json",
        EXPECTED_ROOT_CAUSE_SUMMARY_SHA256,
        lambda value: (
            int(
                (value.get("metrics") or {}).get(
                    "selected_noncomplete_count"
                )
                or 0
            )
            == EXPECTED_NONCOMPLETE_WINNERS
            and bool(
                (value.get("assessment") or {}).get(
                    "selected_noncomplete_policy_recovery_audit_authorized"
                )
            )
        ),
    )
    prior_path, prior = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_prior_common_date_recovery_audit_summary.json",
        EXPECTED_PRIOR_SUMMARY_SHA256,
        lambda value: (
            int(
                (value.get("metrics") or {}).get(
                    "residual_structure_count"
                )
                or 0
            )
            == 2_346_562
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
        ),
    )

    root_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_noncomplete_root_cause_audit.py"
    )
    prior_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "all_structure_prior_common_date_recovery_audit.py"
    )
    multi_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "multi_expiration_lifecycle_recoverability_audit.py"
    )
    _verify_source(root_source, EXPECTED_ROOT_CAUSE_SOURCE_SHA256)
    _verify_source(prior_source, EXPECTED_PRIOR_SOURCE_SHA256)
    _verify_source(multi_source, EXPECTED_MULTI_SOURCE_SHA256)

    root_inputs = root.get("inputs") or {}
    prior_cache = prior.get("cache") or {}
    selected_path = Path(
        clean(root_inputs.get("selected_winners_path"))
    )
    selected_hash = clean(
        root_inputs.get("selected_winners_sha256")
    )
    outcome_glob = clean(
        root_inputs.get("outcome_parquet_glob")
    )
    residual_glob = clean(
        root_inputs.get(
            "residual_classification_parquet_glob"
        )
    )
    multi_glob = clean(
        root_inputs.get(
            "multi_expiration_audit_parquet_glob"
        )
    )
    prior_glob = clean(
        prior_cache.get("prior_recovery_parquet_glob")
    )

    if not selected_path.is_file():
        raise FileNotFoundError(
            f"Selected winner Parquet is missing: {selected_path}"
        )
    if not selected_hash or sha256(selected_path) != selected_hash:
        raise ValueError(
            "Selected winner Parquet does not match the pinned summary."
        )
    for label, value in (
        ("outcome_parquet_glob", outcome_glob),
        ("residual_classification_parquet_glob", residual_glob),
        ("prior_recovery_parquet_glob", prior_glob),
        ("multi_expiration_audit_parquet_glob", multi_glob),
    ):
        if not value:
            raise ValueError(f"Missing {label}")

    return {
        "root_summary_path": root_path,
        "root_summary": root,
        "prior_summary_path": prior_path,
        "prior_summary": prior,
        "multi_summary_path": multi_path,
        "multi_summary": multi,
        "root_source_path": root_source,
        "prior_source_path": prior_source,
        "multi_source_path": multi_source,
        "selected_winners_path": selected_path,
        "outcome_parquet_glob": outcome_glob.replace("\\", "/"),
        "residual_classification_parquet_glob":
            residual_glob.replace("\\", "/"),
        "prior_recovery_parquet_glob":
            prior_glob.replace("\\", "/"),
        "multi_expiration_audit_parquet_glob":
            multi_glob.replace("\\", "/"),
    }


def _values_sql(
    rows: Sequence[Mapping[str, Any]],
    columns: Sequence[str],
) -> str:
    output = []
    for row in rows:
        values = []
        for column in columns:
            value = row[column]
            if isinstance(value, bool):
                values.append("TRUE" if value else "FALSE")
            elif isinstance(value, (int, float)):
                values.append(repr(value))
            else:
                values.append(sql_literal(clean(value)))
        output.append("(" + ",".join(values) + ")")
    return ",".join(output)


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
        CREATE VIEW prior_recovery AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["prior_recovery_parquet_glob"])},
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
        CREATE TEMP TABLE selected_noncomplete AS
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
               o.data_state
          FROM selected_winners s
          JOIN outcome_rows o USING (structure_id)
         WHERE o.data_state<>'complete'
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE same_base AS
        SELECT n.*,
               r.primary_reason,
               r.reason_family,
               r.target_exit_date,
               r.earliest_expiration,
               r.first_original_common_any_layer_date,
               r.first_extension_common_layer_date,
               r.first_extension_common_layer_forward_days,
               p.latest_prior_common_layer_date,
               p.prior_calendar_days,
               p.realized_holding_calendar_days,
               p.holding_period_shortfall_fraction
          FROM selected_noncomplete n
          JOIN residual_classifications r USING (structure_id)
          LEFT JOIN prior_recovery p USING (structure_id)
         WHERE n.outcome_geometry_class='same_expiration'
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE multi_base AS
        SELECT n.*,
               m.recoverability_class,
               m.lifecycle_requirement_class,
               m.scheduled_target_exit_date,
               m.earliest_expiration,
               m.first_common_on_or_after_target,
               m.last_common_before_target,
               m.forward_days_to_common_close,
               m.prior_days_to_common_close,
               m.prior_holding_period_shortfall_fraction
          FROM selected_noncomplete n
          JOIN multi_expiration_audit m USING (structure_id)
         WHERE n.outcome_geometry_class='multi_expiration'
        """
    )

    same_columns = (
        "policy_id",
        "maximum_forward_calendar_days",
        "allow_deterministic_cross_layer",
        "maximum_prior_calendar_days",
        "maximum_holding_period_shortfall_fraction",
        "is_locked_baseline",
        "is_review_envelope",
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE same_policies AS
        SELECT *
          FROM (
            VALUES {_values_sql(same_policy_grid(), same_columns)}
          ) AS values_table(
            {",".join(same_columns)}
          )
        """
    )
    multi_columns = (
        "policy_id",
        "maximum_forward_calendar_days",
        "maximum_prior_calendar_days",
        "maximum_holding_period_shortfall_fraction",
        "is_locked_baseline",
        "is_review_envelope",
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE multi_policies AS
        SELECT *
          FROM (
            VALUES {_values_sql(multi_policy_grid(), multi_columns)}
          ) AS values_table(
            {",".join(multi_columns)}
          )
        """
    )

    connection.execute(
        """
        CREATE TEMP TABLE same_evaluations AS
        SELECT p.*,
               b.*,
               CASE
                 WHEN b.first_extension_common_layer_forward_days
                          BETWEEN 11
                          AND p.maximum_forward_calendar_days
                   THEN 1 ELSE 0
               END::INTEGER AS forward_extension_eligible_flag,
               CASE
                 WHEN p.allow_deterministic_cross_layer
                  AND b.primary_reason=
                      'common_date_exists_only_across_source_layers'
                  AND b.first_original_common_any_layer_date IS NOT NULL
                   THEN 1 ELSE 0
               END::INTEGER AS cross_layer_eligible_flag,
               CASE
                 WHEN b.latest_prior_common_layer_date IS NOT NULL
                  AND b.prior_calendar_days
                          <=p.maximum_prior_calendar_days
                  AND b.holding_period_shortfall_fraction
                          <=p.maximum_holding_period_shortfall_fraction
                   THEN 1 ELSE 0
               END::INTEGER AS prior_close_eligible_flag,
               CASE
                 WHEN b.first_extension_common_layer_forward_days
                          BETWEEN 11
                          AND p.maximum_forward_calendar_days
                   THEN 'forward_extension_common_layer'
                 WHEN p.allow_deterministic_cross_layer
                  AND b.primary_reason=
                      'common_date_exists_only_across_source_layers'
                  AND b.first_original_common_any_layer_date IS NOT NULL
                   THEN 'deterministic_cross_layer_exact_date'
                 WHEN b.latest_prior_common_layer_date IS NOT NULL
                  AND b.prior_calendar_days
                          <=p.maximum_prior_calendar_days
                  AND b.holding_period_shortfall_fraction
                          <=p.maximum_holding_period_shortfall_fraction
                   THEN 'bounded_prior_common_layer_date'
                 ELSE 'unrecovered'
               END AS selected_recovery_source
          FROM same_policies p
          CROSS JOIN same_base b
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE multi_evaluations AS
        SELECT p.*,
               b.*,
               CASE
                 WHEN b.forward_days_to_common_close
                          BETWEEN 11
                          AND p.maximum_forward_calendar_days
                   THEN 1 ELSE 0
               END::INTEGER AS forward_extension_eligible_flag,
               CASE
                 WHEN b.last_common_before_target IS NOT NULL
                  AND b.prior_days_to_common_close
                          <=p.maximum_prior_calendar_days
                  AND b.prior_holding_period_shortfall_fraction
                          <=p.maximum_holding_period_shortfall_fraction
                   THEN 1 ELSE 0
               END::INTEGER AS prior_close_eligible_flag,
               CASE
                 WHEN b.forward_days_to_common_close
                          BETWEEN 11
                          AND p.maximum_forward_calendar_days
                   THEN 'forward_extension_common_date'
                 WHEN b.last_common_before_target IS NOT NULL
                  AND b.prior_days_to_common_close
                          <=p.maximum_prior_calendar_days
                  AND b.prior_holding_period_shortfall_fraction
                          <=p.maximum_holding_period_shortfall_fraction
                   THEN 'bounded_prior_common_date'
                 ELSE 'unrecovered'
               END AS selected_recovery_source
          FROM multi_policies p
          CROSS JOIN multi_base b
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


def run_grid(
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
                "root_summary_sha256":
                    sha256(inputs["root_summary_path"]),
                "prior_summary_sha256":
                    sha256(inputs["prior_summary_path"]),
                "multi_summary_sha256":
                    sha256(inputs["multi_summary_path"]),
                "selected_winners_sha256":
                    sha256(inputs["selected_winners_path"]),
                "same_policy_grid": same_policy_grid(),
                "multi_policy_grid": multi_policy_grid(),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_noncomplete_policy_recovery_grid_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    source_counts = connection.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM selected_winners)::BIGINT,
          (SELECT COUNT(*) FROM selected_noncomplete)::BIGINT,
          (SELECT COUNT(DISTINCT structure_id)
             FROM selected_noncomplete)::BIGINT,
          (SELECT COUNT(*) FROM same_base)::BIGINT,
          (SELECT COUNT(*) FROM multi_base)::BIGINT,
          (SELECT COUNT(*) FROM same_base
            WHERE primary_reason IS NULL)::BIGINT,
          (SELECT COUNT(*) FROM same_base
            WHERE latest_prior_common_layer_date IS NULL
              AND prior_calendar_days IS NOT NULL)::BIGINT,
          (SELECT COUNT(*) FROM multi_base
            WHERE recoverability_class IS NULL)::BIGINT,
          (SELECT COUNT(*) FROM selected_noncomplete
            WHERE data_state='complete')::BIGINT
        """
    ).fetchone()

    same_grid_rows = _query_dicts(
        connection,
        """
        SELECT policy_id,
               maximum_forward_calendar_days,
               allow_deterministic_cross_layer,
               maximum_prior_calendar_days,
               maximum_holding_period_shortfall_fraction,
               is_locked_baseline,
               is_review_envelope,
               COUNT(*)::BIGINT AS selected_noncomplete_count,
               SUM(CASE WHEN selected_recovery_source<>'unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_count,
               SUM(CASE WHEN selected_recovery_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS unrecovered_count,
               SUM(CASE WHEN selected_recovery_source=
                                  'forward_extension_common_layer'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS selected_forward_extension_count,
               SUM(CASE WHEN selected_recovery_source=
                                  'deterministic_cross_layer_exact_date'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS selected_cross_layer_count,
               SUM(CASE WHEN selected_recovery_source=
                                  'bounded_prior_common_layer_date'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS selected_prior_close_count,
               SUM(forward_extension_eligible_flag)::BIGINT
                   AS forward_eligible_count,
               SUM(cross_layer_eligible_flag)::BIGINT
                   AS cross_layer_eligible_count,
               SUM(prior_close_eligible_flag)::BIGINT
                   AS prior_eligible_count,
               SUM(CASE WHEN selected_recovery_source<>'unrecovered'
                              AND is_current_control
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_current_control_count,
               SUM(CASE WHEN selected_recovery_source<>'unrecovered'
                              AND NOT is_current_control
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_alternative_count
          FROM same_evaluations
         GROUP BY 1,2,3,4,5,6,7
         ORDER BY 2,3,4,5
        """,
    )
    multi_grid_rows = _query_dicts(
        connection,
        """
        SELECT policy_id,
               maximum_forward_calendar_days,
               maximum_prior_calendar_days,
               maximum_holding_period_shortfall_fraction,
               is_locked_baseline,
               is_review_envelope,
               COUNT(*)::BIGINT AS selected_noncomplete_count,
               SUM(CASE WHEN selected_recovery_source<>'unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_count,
               SUM(CASE WHEN selected_recovery_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS unrecovered_count,
               SUM(CASE WHEN selected_recovery_source=
                                  'forward_extension_common_date'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS selected_forward_extension_count,
               SUM(CASE WHEN selected_recovery_source=
                                  'bounded_prior_common_date'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS selected_prior_close_count,
               SUM(forward_extension_eligible_flag)::BIGINT
                   AS forward_eligible_count,
               SUM(prior_close_eligible_flag)::BIGINT
                   AS prior_eligible_count,
               SUM(CASE WHEN selected_recovery_source<>'unrecovered'
                              AND is_current_control
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_current_control_count,
               SUM(CASE WHEN selected_recovery_source<>'unrecovered'
                              AND NOT is_current_control
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_alternative_count
          FROM multi_evaluations
         GROUP BY 1,2,3,4,5,6
         ORDER BY 2,3,4
        """,
    )

    same_by_reason = _query_dicts(
        connection,
        """
        SELECT policy_id,
               maximum_forward_calendar_days,
               allow_deterministic_cross_layer,
               maximum_prior_calendar_days,
               maximum_holding_period_shortfall_fraction,
               primary_reason,
               COUNT(*)::BIGINT AS selected_noncomplete_count,
               SUM(CASE WHEN selected_recovery_source<>'unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_count,
               SUM(CASE WHEN selected_recovery_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS unrecovered_count
          FROM same_evaluations
         GROUP BY 1,2,3,4,5,6
         ORDER BY 1,7 DESC,6
        """,
    )
    multi_by_class = _query_dicts(
        connection,
        """
        SELECT policy_id,
               maximum_forward_calendar_days,
               maximum_prior_calendar_days,
               maximum_holding_period_shortfall_fraction,
               recoverability_class,
               COUNT(*)::BIGINT AS selected_noncomplete_count,
               SUM(CASE WHEN selected_recovery_source<>'unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_count,
               SUM(CASE WHEN selected_recovery_source='unrecovered'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS unrecovered_count
          FROM multi_evaluations
         GROUP BY 1,2,3,4,5
         ORDER BY 1,6 DESC,5
        """,
    )

    same_baseline = next(
        row
        for row in same_grid_rows
        if row["policy_id"] == LOCKED_SAME_POLICY_ID
    )
    same_envelope = next(
        row
        for row in same_grid_rows
        if row["policy_id"]
        == REVIEW_SAME_ENVELOPE_POLICY_ID
    )
    multi_baseline = next(
        row
        for row in multi_grid_rows
        if row["policy_id"] == LOCKED_MULTI_POLICY_ID
    )
    multi_envelope = next(
        row
        for row in multi_grid_rows
        if row["policy_id"]
        == REVIEW_MULTI_ENVELOPE_POLICY_ID
    )

    same_eval_path = (
        cache_root
        / "signalforge_selected_same_expiration_policy_evaluations.parquet"
    )
    multi_eval_path = (
        cache_root
        / "signalforge_selected_multi_expiration_policy_evaluations.parquet"
    )
    envelope_path = (
        cache_root
        / "signalforge_selected_noncomplete_review_envelope_candidates.parquet"
    )
    connection.execute(
        f"""
        COPY (
          SELECT * FROM same_evaluations
          ORDER BY policy_id,structure_id
        ) TO {sql_literal(same_eval_path.as_posix())}
        (FORMAT PARQUET,COMPRESSION ZSTD)
        """
    )
    connection.execute(
        f"""
        COPY (
          SELECT * FROM multi_evaluations
          ORDER BY policy_id,structure_id
        ) TO {sql_literal(multi_eval_path.as_posix())}
        (FORMAT PARQUET,COMPRESSION ZSTD)
        """
    )
    connection.execute(
        f"""
        COPY (
          SELECT 'same_expiration' AS geometry,
                 policy_id,
                 structure_id,
                 decision_date,
                 decision_year,
                 symbol,
                 strategy,
                 holding_period_days,
                 is_current_control,
                 primary_reason AS root_cause,
                 selected_recovery_source,
                 first_extension_common_layer_date
                     AS candidate_forward_close_date,
                 first_original_common_any_layer_date
                     AS candidate_cross_layer_close_date,
                 latest_prior_common_layer_date
                     AS candidate_prior_close_date,
                 first_extension_common_layer_forward_days
                     AS forward_displacement_days,
                 prior_calendar_days,
                 holding_period_shortfall_fraction
            FROM same_evaluations
           WHERE policy_id=
                 {sql_literal(REVIEW_SAME_ENVELOPE_POLICY_ID)}
             AND selected_recovery_source<>'unrecovered'
          UNION ALL BY NAME
          SELECT 'multi_expiration' AS geometry,
                 policy_id,
                 structure_id,
                 decision_date,
                 decision_year,
                 symbol,
                 strategy,
                 holding_period_days,
                 is_current_control,
                 recoverability_class AS root_cause,
                 selected_recovery_source,
                 first_common_on_or_after_target
                     AS candidate_forward_close_date,
                 NULL::DATE AS candidate_cross_layer_close_date,
                 last_common_before_target
                     AS candidate_prior_close_date,
                 forward_days_to_common_close
                     AS forward_displacement_days,
                 prior_days_to_common_close AS prior_calendar_days,
                 prior_holding_period_shortfall_fraction
                     AS holding_period_shortfall_fraction
            FROM multi_evaluations
           WHERE policy_id=
                 {sql_literal(REVIEW_MULTI_ENVELOPE_POLICY_ID)}
             AND selected_recovery_source<>'unrecovered'
          ORDER BY geometry,structure_id
        ) TO {sql_literal(envelope_path.as_posix())}
        (FORMAT PARQUET,COMPRESSION ZSTD)
        """
    )
    envelope_count = int(
        connection.execute(
            f"""
            SELECT COUNT(*)
              FROM read_parquet(
                   {sql_literal(envelope_path.as_posix())}
              )
            """
        ).fetchone()[0]
    )
    envelope_unique = int(
        connection.execute(
            f"""
            SELECT COUNT(DISTINCT structure_id)
              FROM read_parquet(
                   {sql_literal(envelope_path.as_posix())}
              )
            """
        ).fetchone()[0]
    )

    checks = {
        "selected_winners_exact":
            int(source_counts[0]) == EXPECTED_SELECTED_WINNERS,
        "selected_noncomplete_exact":
            int(source_counts[1]) == EXPECTED_NONCOMPLETE_WINNERS,
        "selected_noncomplete_ids_unique":
            int(source_counts[2]) == EXPECTED_NONCOMPLETE_WINNERS,
        "same_noncomplete_exact":
            int(source_counts[3]) == EXPECTED_SAME_NONCOMPLETE,
        "multi_noncomplete_exact":
            int(source_counts[4]) == EXPECTED_MULTI_NONCOMPLETE,
        "same_classification_join_complete":
            int(source_counts[5] or 0) == 0,
        "prior_recovery_join_internally_consistent":
            int(source_counts[6] or 0) == 0,
        "multi_classification_join_complete":
            int(source_counts[7] or 0) == 0,
        "selected_rows_are_noncomplete":
            int(source_counts[8] or 0) == 0,
        "same_policy_count_exact":
            len(same_grid_rows) == len(same_policy_grid()),
        "multi_policy_count_exact":
            len(multi_grid_rows) == len(multi_policy_grid()),
        "locked_same_policy_recovers_zero":
            int(same_baseline["recoverable_count"]) == 0,
        "locked_multi_policy_recovers_zero":
            int(multi_baseline["recoverable_count"]) == 0,
        "same_envelope_not_smaller_than_baseline":
            int(same_envelope["recoverable_count"])
            >= int(same_baseline["recoverable_count"]),
        "multi_envelope_not_smaller_than_baseline":
            int(multi_envelope["recoverable_count"])
            >= int(multi_baseline["recoverable_count"]),
        "review_envelope_ids_unique":
            envelope_count == envelope_unique,
        "review_envelope_within_selected_noncomplete":
            envelope_count <= EXPECTED_NONCOMPLETE_WINNERS,
        "policy_selection_not_performed": True,
        "economics_not_recomputed": True,
        "outcomes_not_rematerialized": True,
        "portfolio_replay_not_performed": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
    }
    blockers = [
        name
        for name, passed in checks.items()
        if not passed
    ]

    paths = {
        "same_grid":
            output_dir
            / "signalforge_selected_same_expiration_policy_recovery_grid.csv",
        "multi_grid":
            output_dir
            / "signalforge_selected_multi_expiration_policy_recovery_grid.csv",
        "same_by_reason":
            output_dir
            / "signalforge_selected_same_policy_recovery_by_root_cause.csv",
        "multi_by_class":
            output_dir
            / "signalforge_selected_multi_policy_recovery_by_class.csv",
    }
    write_csv(paths["same_grid"], same_grid_rows)
    write_csv(paths["multi_grid"], multi_grid_rows)
    write_csv(paths["same_by_reason"], same_by_reason)
    write_csv(paths["multi_by_class"], multi_by_class)

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_noncomplete_"
        "policy_recovery_grid_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_noncomplete_policy_recovery_grid_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "root_cause_summary_path":
                str(inputs["root_summary_path"]),
            "root_cause_summary_sha256":
                sha256(inputs["root_summary_path"]),
            "prior_recovery_summary_path":
                str(inputs["prior_summary_path"]),
            "prior_recovery_summary_sha256":
                sha256(inputs["prior_summary_path"]),
            "multi_recoverability_summary_path":
                str(inputs["multi_summary_path"]),
            "multi_recoverability_summary_sha256":
                sha256(inputs["multi_summary_path"]),
            "selected_winners_path":
                str(inputs["selected_winners_path"]),
            "selected_winners_sha256":
                sha256(inputs["selected_winners_path"]),
        },
        "grid_contract": {
            "same_forward_caps":
                list(SAME_FORWARD_CAPS),
            "same_cross_layer_flags":
                list(SAME_CROSS_LAYER_FLAGS),
            "same_prior_configs": [
                {
                    "maximum_prior_calendar_days": days,
                    "maximum_holding_period_shortfall_fraction":
                        shortfall,
                }
                for days, shortfall in SAME_PRIOR_CONFIGS
            ],
            "multi_forward_caps":
                list(MULTI_FORWARD_CAPS),
            "multi_prior_configs": [
                {
                    "maximum_prior_calendar_days": days,
                    "maximum_holding_period_shortfall_fraction":
                        shortfall,
                }
                for days, shortfall in MULTI_PRIOR_CONFIGS
            ],
            "same_recovery_precedence": [
                "forward_extension_common_layer",
                "deterministic_cross_layer_exact_date",
                "bounded_prior_common_layer_date",
                "unrecovered",
            ],
            "multi_recovery_precedence": [
                "forward_extension_common_date",
                "bounded_prior_common_date",
                "unrecovered",
            ],
            "locked_same_policy_id":
                LOCKED_SAME_POLICY_ID,
            "review_same_envelope_policy_id":
                REVIEW_SAME_ENVELOPE_POLICY_ID,
            "locked_multi_policy_id":
                LOCKED_MULTI_POLICY_ID,
            "review_multi_envelope_policy_id":
                REVIEW_MULTI_ENVELOPE_POLICY_ID,
            "review_envelope_is_not_selected_policy": True,
            "future_profitability_used": False,
            "realized_outcome_used_to_choose_policy": False,
        },
        "metrics": {
            "selected_noncomplete_count":
                EXPECTED_NONCOMPLETE_WINNERS,
            "same_expiration_noncomplete_count":
                EXPECTED_SAME_NONCOMPLETE,
            "multi_expiration_noncomplete_count":
                EXPECTED_MULTI_NONCOMPLETE,
            "same_policy_count":
                len(same_grid_rows),
            "multi_policy_count":
                len(multi_grid_rows),
            "locked_same_recoverable_count":
                int(same_baseline["recoverable_count"]),
            "review_same_envelope_recoverable_count":
                int(same_envelope["recoverable_count"]),
            "review_same_envelope_forward_count":
                int(
                    same_envelope[
                        "selected_forward_extension_count"
                    ]
                ),
            "review_same_envelope_cross_layer_count":
                int(
                    same_envelope[
                        "selected_cross_layer_count"
                    ]
                ),
            "review_same_envelope_prior_count":
                int(
                    same_envelope[
                        "selected_prior_close_count"
                    ]
                ),
            "locked_multi_recoverable_count":
                int(multi_baseline["recoverable_count"]),
            "review_multi_envelope_recoverable_count":
                int(multi_envelope["recoverable_count"]),
            "review_multi_envelope_forward_count":
                int(
                    multi_envelope[
                        "selected_forward_extension_count"
                    ]
                ),
            "review_multi_envelope_prior_count":
                int(
                    multi_envelope[
                        "selected_prior_close_count"
                    ]
                ),
            "combined_review_envelope_candidate_count":
                envelope_count,
            "combined_review_envelope_remaining_count":
                EXPECTED_NONCOMPLETE_WINNERS
                - envelope_count,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "same_policy_evaluations_path":
                str(same_eval_path),
            "same_policy_evaluations_sha256":
                sha256(same_eval_path),
            "multi_policy_evaluations_path":
                str(multi_eval_path),
            "multi_policy_evaluations_sha256":
                sha256(multi_eval_path),
            "review_envelope_candidates_path":
                str(envelope_path),
            "review_envelope_candidates_sha256":
                sha256(envelope_path),
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "assessment": {
            "policy_grid_complete": not blockers,
            "policy_decision_lock_authorized": not blockers,
            "economic_preflight_authorized": False,
            "outcome_rematerialization_authorized": False,
            "complete_decision_stream_portfolio_claim_authorized":
                False,
            "observed_outcome_portfolio_replay_still_authorized":
                not blockers,
            "expectancy_training_authorized": False,
            "interpretation": (
                "The grid measures how selected noncomplete decisions move "
                "under prespecified date, shortfall and provenance bounds. "
                "It is an outcome-blind recovery sensitivity analysis. The "
                "broad review envelope is an upper-bound candidate set, not "
                "an approved lifecycle policy."
            ),
        },
        "recommended_next_action": (
            "review the same- and multi-expiration recovery curves and lock "
            "one bounded policy per geometry. Only after a policy lock should "
            "the selected recovered candidates proceed to an economic "
            "preflight. Do not merge outcomes or claim complete-stream "
            "portfolio performance from the review envelope."
            if not blockers
            else "resolve policy recovery grid blockers before policy review."
        ),
        "canonical_mutation_policy": "none",
        "policy_selected": False,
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
        "--- selected noncomplete policy recovery grid compact ---",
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
        "review_same_envelope_recoverable_count: "
        f"{int(same_envelope['recoverable_count']):,}",
        flush=True,
    )
    print(
        "review_multi_envelope_recoverable_count: "
        f"{int(multi_envelope['recoverable_count']):,}",
        flush=True,
    )
    print(
        "combined_review_envelope_candidate_count: "
        f"{envelope_count:,}",
        flush=True,
    )
    print(
        "policy_decision_lock_authorized: "
        f"{summary['assessment']['policy_decision_lock_authorized']}",
        flush=True,
    )
    print("economic_preflight_authorized: False", flush=True)
    print("policy_selected: False", flush=True)
    print("portfolio_replay_performed: False", flush=True)
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: "
        f"{summary['recommended_next_action']}",
        flush=True,
    )
    return summary
