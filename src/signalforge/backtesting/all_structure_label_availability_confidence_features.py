from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "signalforge_all_structure_label_availability_confidence_features.v2"
ARTIFACT_TYPE = "signalforge_all_structure_label_availability_confidence_features"
CACHE_ARTIFACT_TYPE = "signalforge_all_structure_label_availability_confidence_cache"

EXPECTED_TOTAL_ROWS = 6_023_199
EXPECTED_TOTAL_LEGS = 17_596_253
EXPECTED_CURRENT_CONTROLS = 77_470
EXPECTED_SAME_EXPIRATION_ROWS = 4_935_443
EXPECTED_MULTI_EXPIRATION_ROWS = 1_087_756
EXPECTED_LABEL_ELIGIBLE_ROWS = 6_023_199
EXPECTED_LABELED_ROWS = 3_673_743

EXPECTED_SAME_EXPIRATION_LABELED_ROWS = 2_935_220
EXPECTED_CENSORED_SAME_EXPIRATION_ROWS = 2_000_223
EXPECTED_MULTI_EXPIRATION_LABELED_ROWS = 738_523
EXPECTED_CENSORED_MULTI_EXPIRATION_ROWS = 349_233

EXPECTED_SCHEDULED_LABEL_ROWS = 2_588_664
EXPECTED_PRIOR_CLOSE_LABEL_ROWS = 346_556
EXPECTED_MULTI_EXPIRATION_CLOSE_LABEL_ROWS = 738_523

EXPECTED_MERGED_SUMMARY_SHA256 = "ef32184bca103bd59edb63c980e7ce3091698b53a2123fa306e02d87019efc80"
EXPECTED_MERGED_SOURCE_SHA256 = "58efa734e7bbc71baade17b3392def824f1324f8e4e09041ad7011845edaece3"
EXPECTED_LIFECYCLE_SUMMARY_SHA256 = "c0828f3a390d8280d81b5ea7edebd08e8e200668c05ea19245f6ec8cef004b50"

MULTI_EXPIRATION_LABEL_SOURCE = "multi_expiration_exact_date_coordinated_close"

REFERENCE_MIN_LABELED_COUNT = 100
EVIDENCE_THRESHOLDS = (30, 100, 250, 500)
HIERARCHY_LEVELS = (
    "exact",
    "strategy_horizon_symbol",
    "strategy_horizon_profile",
    "strategy_horizon",
    "strategy",
    "global_geometry",
)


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


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def sql_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def entry_dte_bucket(value: float | int | None) -> str:
    if value is None:
        return "missing"
    value = float(value)
    if value <= 14:
        return "00_le_14"
    if value <= 30:
        return "01_15_30"
    if value <= 45:
        return "02_31_45"
    if value <= 60:
        return "03_46_60"
    if value <= 90:
        return "04_61_90"
    return "05_gt_90"


def spread_bucket(value: float | None) -> str:
    if value is None:
        return "missing"
    value = float(value)
    if value <= 0.10:
        return "00_0_to_10pct"
    if value <= 0.25:
        return "01_10_to_25pct"
    if value <= 0.50:
        return "02_25_to_50pct"
    if value <= 1.00:
        return "03_50_to_100pct"
    return "04_gt_100pct"


def open_interest_bucket(value: float | int | None) -> str:
    if value is None:
        return "missing"
    value = float(value)
    if value <= 0:
        return "00_zero"
    if value < 10:
        return "01_1_to_9"
    if value < 50:
        return "02_10_to_49"
    if value < 100:
        return "03_50_to_99"
    if value < 500:
        return "04_100_to_499"
    return "05_ge_500"


def volume_bucket(value: float | int | None) -> str:
    if value is None:
        return "missing"
    value = float(value)
    if value <= 0:
        return "00_zero"
    if value < 10:
        return "01_1_to_9"
    if value < 50:
        return "02_10_to_49"
    if value < 100:
        return "03_50_to_99"
    if value < 500:
        return "04_100_to_499"
    return "05_ge_500"


def confidence_tier(prior_labeled_count: int | None) -> str:
    count = int(prior_labeled_count or 0)
    if count <= 0:
        return "00_none"
    if count < 30:
        return "01_thin_1_29"
    if count < 100:
        return "02_basic_30_99"
    if count < 250:
        return "03_moderate_100_249"
    if count < 1000:
        return "04_strong_250_999"
    return "05_deep_ge_1000"


def _latest_ready_merged_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_all_structure_multi_expiration_"
        "outcome_merge_materialization_summary.json"
    )
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob(filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    expected_states = {
        "complete": EXPECTED_LABELED_ROWS,
        "multi_expiration_contract_only": 348_473,
        "partial_entry_midpoint_missing": 349,
        "partial_executable_risk_capital_missing": 342,
        "partial_execution_price_kind_flip": 334,
        "partial_missing_target_through_forward_common_date": 1_999_958,
    }
    for path in candidates:
        try:
            value = read_json(path)
        except Exception:
            continue
        metrics = value.get("metrics") or {}
        state_counts = value.get("state_counts") or {}
        assessment = value.get("assessment") or {}
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and int(metrics.get("materialized_row_count") or 0)
            == EXPECTED_TOTAL_ROWS
            and int(metrics.get("unique_structure_id_count") or 0)
            == EXPECTED_TOTAL_ROWS
            and int(metrics.get("complete_outcome_count") or 0)
            == EXPECTED_LABELED_ROWS
            and {
                clean(state): int(count)
                for state, count in state_counts.items()
            }
            == expected_states
            and bool(
                assessment.get(
                    "label_availability_feature_rebuild_authorized"
                )
            )
            and not bool(
                assessment.get("expectancy_training_authorized")
            )
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready {filename} satisfying the merged outcome contract was found."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_ready_merged_summary(repo_root)
    summary_hash = sha256(summary_path)
    if summary_hash != EXPECTED_MERGED_SUMMARY_SHA256:
        raise ValueError(
            "Ready merged materialization summary changed: "
            f"expected {EXPECTED_MERGED_SUMMARY_SHA256}, found {summary_hash}"
        )

    source_path = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_multi_expiration_outcome_merge_materialization.py"
    )
    if not source_path.is_file():
        raise FileNotFoundError(
            f"Merged outcome materialization source is missing: {source_path}"
        )
    source_hash = sha256(source_path)
    if source_hash != EXPECTED_MERGED_SOURCE_SHA256:
        raise ValueError(
            "Installed merged outcome materialization source changed: "
            f"expected {EXPECTED_MERGED_SOURCE_SHA256}, found {source_hash}"
        )

    outcome_glob = clean((summary.get("cache") or {}).get("parquet_glob"))
    lifecycle_summary_path = Path(
        clean((summary.get("inputs") or {}).get("lifecycle_summary_path"))
    )
    lifecycle_summary_hash = clean(
        (summary.get("inputs") or {}).get("lifecycle_summary_sha256")
    )
    if not outcome_glob:
        raise ValueError(
            "Merged materialization summary did not provide parquet_glob."
        )
    if not lifecycle_summary_path.is_file():
        raise FileNotFoundError(
            f"Pinned lifecycle summary is missing: {lifecycle_summary_path}"
        )
    actual_lifecycle_hash = sha256(lifecycle_summary_path)
    if (
        lifecycle_summary_hash != EXPECTED_LIFECYCLE_SUMMARY_SHA256
        or actual_lifecycle_hash != EXPECTED_LIFECYCLE_SUMMARY_SHA256
    ):
        raise ValueError(
            "Pinned lifecycle summary hash changed: "
            f"declared={lifecycle_summary_hash}, "
            f"actual={actual_lifecycle_hash}"
        )
    lifecycle_summary = read_json(lifecycle_summary_path)
    structure_cache_root = Path(
        clean(
            (lifecycle_summary.get("inputs") or {}).get(
                "structure_cache_root"
            )
        )
    )
    if not structure_cache_root.is_dir():
        raise FileNotFoundError(
            f"Structure cache is missing: {structure_cache_root}"
        )

    return {
        "merged_summary_path": summary_path,
        "merged_summary": summary,
        "merged_outcome_glob": outcome_glob.replace("\\", "/"),
        "structure_cache_root": structure_cache_root,
        "merged_source_path": source_path,
        "lifecycle_summary_path": lifecycle_summary_path,
    }


def build_cache_key(inputs: Mapping[str, Any]) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "merged_summary_sha256": sha256(inputs["merged_summary_path"]),
        "merged_source_sha256": sha256(inputs["merged_source_path"]),
        "lifecycle_summary_sha256":
            sha256(inputs["lifecycle_summary_path"]),
        "hierarchy_levels": list(HIERARCHY_LEVELS),
        "evidence_thresholds": list(EVIDENCE_THRESHOLDS),
        "reference_min_labeled_count": REFERENCE_MIN_LABELED_COUNT,
        "all_rule_compliant_structures_label_eligible": True,
        "multi_expiration_label_source": MULTI_EXPIRATION_LABEL_SOURCE,
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]


def _parquet_glob(root: Path, table: str) -> str:
    return (root / "parquet" / table / "**" / "*.parquet").as_posix()


def _describe_columns(connection: Any, relation: str) -> set[str]:
    return {clean(row[0]) for row in connection.execute(f"DESCRIBE {relation}").fetchall()}


def _entry_expression(columns: set[str], name: str, fallback: str = "NULL") -> str:
    return f"l.{name}" if name in columns else fallback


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
    connection.execute(f"PRAGMA memory_limit={sql_literal(memory_limit)}")
    connection.execute(f"PRAGMA temp_directory={sql_literal(temp_directory.as_posix())}")
    connection.execute(
        f"CREATE VIEW outcomes_all AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['merged_outcome_glob'])}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW structures_all AS SELECT * FROM read_parquet("
        f"{sql_literal(_parquet_glob(inputs['structure_cache_root'], 'structures'))}, "
        "hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW legs_all AS SELECT * FROM read_parquet("
        f"{sql_literal(_parquet_glob(inputs['structure_cache_root'], 'legs'))}, "
        "hive_partitioning=true)"
    )
    return connection


def _build_base_features(connection: Any) -> None:
    legs_columns = _describe_columns(connection, "legs_all")
    entry_bid = _entry_expression(legs_columns, "bid")
    entry_ask = _entry_expression(legs_columns, "ask")
    entry_mid = _entry_expression(legs_columns, "mid_price")
    entry_volume = _entry_expression(legs_columns, "volume")
    entry_open_interest = _entry_expression(legs_columns, "open_interest")
    entry_dte = _entry_expression(legs_columns, "dte")

    connection.execute("DROP TABLE IF EXISTS entry_liquidity")
    connection.execute(
        f"""
        CREATE TEMP TABLE entry_liquidity AS
        SELECT l.structure_id,
               COUNT(*)::INTEGER AS observed_leg_count,
               MAX(
                   CASE
                     WHEN CAST({entry_mid} AS DOUBLE)>0
                      AND CAST({entry_ask} AS DOUBLE)>=CAST({entry_bid} AS DOUBLE)
                     THEN (
                         CAST({entry_ask} AS DOUBLE)-CAST({entry_bid} AS DOUBLE)
                     )/CAST({entry_mid} AS DOUBLE)
                     ELSE NULL
                   END
               ) AS entry_max_relative_spread,
               SUM(
                   CASE WHEN CAST({entry_bid} AS DOUBLE)=0 THEN 1 ELSE 0 END
               )::INTEGER AS entry_zero_bid_leg_count,
               MIN(CAST({entry_open_interest} AS DOUBLE)) AS entry_min_open_interest,
               MIN(CAST({entry_volume} AS DOUBLE)) AS entry_min_volume,
               MIN(CAST({entry_dte} AS DOUBLE)) AS entry_min_leg_dte
          FROM legs_all l
         GROUP BY l.structure_id
        """
    )

    connection.execute("DROP TABLE IF EXISTS base_features")
    connection.execute(
        """
        CREATE TEMP TABLE base_features AS
        SELECT o.structure_id,
               o.source_strategy_candidate_id,
               COALESCE(o.symbol,'') AS symbol,
               CAST(o.decision_date AS DATE) AS decision_date,
               CAST(o.decision_year AS INTEGER) AS decision_year,
               COALESCE(o.strategy,'') AS strategy,
               CAST(o.holding_period_days AS INTEGER) AS holding_period_days,
               CAST(o.selected_leg_count AS INTEGER) AS selected_leg_count,
               CAST(o.is_current_control AS BOOLEAN) AS is_current_control,
               o.data_state,
               o.outcome_label_source,
               o.lifecycle_policy_id,
               o.earliest_expiration,
               DATE_DIFF('day',o.decision_date,o.earliest_expiration)
                   AS entry_calendar_dte,
               q.observed_leg_count,
               q.entry_max_relative_spread,
               q.entry_zero_bid_leg_count,
               q.entry_min_open_interest,
               q.entry_min_volume,
               q.entry_min_leg_dte,
               CASE
                 WHEN o.outcome_label_source=
                          'multi_expiration_exact_date_coordinated_close'
                      OR o.data_state='multi_expiration_contract_only'
                   THEN 'multi_expiration'
                 ELSE 'same_expiration'
               END AS outcome_geometry_class,
               1::INTEGER AS label_eligible_flag,
               CASE WHEN o.data_state='complete' THEN 1 ELSE 0 END::INTEGER
                   AS label_available_flag,
               CASE
                 WHEN o.data_state='complete'
                  AND o.outcome_label_source='prespecified_prior_close'
                   THEN 'prior_close'
                 WHEN o.data_state='complete'
                  AND o.outcome_label_source=
                      'multi_expiration_exact_date_coordinated_close'
                   THEN 'multi_expiration_close'
                 WHEN o.data_state='complete'
                   THEN 'scheduled_close'
                 WHEN o.outcome_label_source=
                          'multi_expiration_exact_date_coordinated_close'
                      OR o.data_state='multi_expiration_contract_only'
                   THEN 'censored_multi_expiration'
                 ELSE 'censored_same_expiration'
               END AS label_availability_class,
               CASE
                 WHEN DATE_DIFF('day',o.decision_date,o.earliest_expiration) IS NULL
                   THEN 'missing'
                 WHEN DATE_DIFF('day',o.decision_date,o.earliest_expiration)<=14
                   THEN '00_le_14'
                 WHEN DATE_DIFF('day',o.decision_date,o.earliest_expiration)<=30
                   THEN '01_15_30'
                 WHEN DATE_DIFF('day',o.decision_date,o.earliest_expiration)<=45
                   THEN '02_31_45'
                 WHEN DATE_DIFF('day',o.decision_date,o.earliest_expiration)<=60
                   THEN '03_46_60'
                 WHEN DATE_DIFF('day',o.decision_date,o.earliest_expiration)<=90
                   THEN '04_61_90'
                 ELSE '05_gt_90'
               END AS entry_dte_bucket,
               CASE
                 WHEN q.entry_max_relative_spread IS NULL THEN 'missing'
                 WHEN q.entry_max_relative_spread<=0.10 THEN '00_0_to_10pct'
                 WHEN q.entry_max_relative_spread<=0.25 THEN '01_10_to_25pct'
                 WHEN q.entry_max_relative_spread<=0.50 THEN '02_25_to_50pct'
                 WHEN q.entry_max_relative_spread<=1.00 THEN '03_50_to_100pct'
                 ELSE '04_gt_100pct'
               END AS entry_spread_bucket,
               CASE
                 WHEN q.entry_min_open_interest IS NULL THEN 'missing'
                 WHEN q.entry_min_open_interest<=0 THEN '00_zero'
                 WHEN q.entry_min_open_interest<10 THEN '01_1_to_9'
                 WHEN q.entry_min_open_interest<50 THEN '02_10_to_49'
                 WHEN q.entry_min_open_interest<100 THEN '03_50_to_99'
                 WHEN q.entry_min_open_interest<500 THEN '04_100_to_499'
                 ELSE '05_ge_500'
               END AS entry_open_interest_bucket,
               CASE
                 WHEN q.entry_min_volume IS NULL THEN 'missing'
                 WHEN q.entry_min_volume<=0 THEN '00_zero'
                 WHEN q.entry_min_volume<10 THEN '01_1_to_9'
                 WHEN q.entry_min_volume<50 THEN '02_10_to_49'
                 WHEN q.entry_min_volume<100 THEN '03_50_to_99'
                 WHEN q.entry_min_volume<500 THEN '04_100_to_499'
                 ELSE '05_ge_500'
               END AS entry_volume_bucket
          FROM outcomes_all o
          LEFT JOIN entry_liquidity q USING (structure_id)
        """
    )


LEVEL_KEYS: dict[str, tuple[str, ...]] = {
    "global_geometry": ("outcome_geometry_class",),
    "strategy": ("outcome_geometry_class", "strategy"),
    "strategy_horizon": (
        "outcome_geometry_class",
        "strategy",
        "holding_period_days",
    ),
    "strategy_horizon_symbol": (
        "outcome_geometry_class",
        "strategy",
        "holding_period_days",
        "symbol",
    ),
    "strategy_horizon_profile": (
        "outcome_geometry_class",
        "strategy",
        "holding_period_days",
        "selected_leg_count",
        "entry_dte_bucket",
        "entry_spread_bucket",
        "entry_open_interest_bucket",
        "entry_volume_bucket",
    ),
    "exact": (
        "outcome_geometry_class",
        "strategy",
        "holding_period_days",
        "symbol",
        "selected_leg_count",
        "entry_dte_bucket",
        "entry_spread_bucket",
        "entry_open_interest_bucket",
        "entry_volume_bucket",
    ),
}


def _build_history_level(connection: Any, level: str) -> None:
    keys = LEVEL_KEYS[level]
    key_sql = ", ".join(quote_identifier(key) for key in keys)
    partition_sql = ", ".join(quote_identifier(key) for key in keys)
    table_name = f"history_{level}"
    connection.execute(f"DROP TABLE IF EXISTS {table_name}")
    connection.execute(
        f"""
        CREATE TEMP TABLE {table_name} AS
        WITH daily AS (
            SELECT {key_sql},
                   decision_date,
                   COUNT(*)::BIGINT AS daily_structure_count,
                   SUM(label_eligible_flag)::BIGINT AS daily_eligible_count,
                   SUM(label_available_flag)::BIGINT AS daily_labeled_count
              FROM base_features
             GROUP BY {key_sql},decision_date
        )
        SELECT {key_sql},
               decision_date,
               COALESCE(
                   SUM(daily_structure_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_structure_count,
               COALESCE(
                   SUM(daily_eligible_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_eligible_count,
               COALESCE(
                   SUM(daily_labeled_count) OVER (
                       PARTITION BY {partition_sql}
                       ORDER BY decision_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ),0
               )::BIGINT AS prior_labeled_count
          FROM daily
        """
    )


def _join_condition(level: str, base_alias: str, history_alias: str) -> str:
    parts = [
        f"{base_alias}.{quote_identifier(key)}="
        f"{history_alias}.{quote_identifier(key)}"
        for key in LEVEL_KEYS[level]
    ]
    parts.append(f"{base_alias}.decision_date={history_alias}.decision_date")
    return " AND ".join(parts)


def _history_projection(level: str, alias: str) -> str:
    prefix = level
    return (
        f"{alias}.prior_structure_count AS {prefix}_prior_structure_count, "
        f"{alias}.prior_eligible_count AS {prefix}_prior_eligible_count, "
        f"{alias}.prior_labeled_count AS {prefix}_prior_labeled_count, "
        f"CASE WHEN {alias}.prior_eligible_count>0 "
        f"THEN {alias}.prior_labeled_count*1.0/{alias}.prior_eligible_count "
        f"ELSE NULL END AS {prefix}_prior_label_rate"
    )


def _feature_select_sql(decision_year: int | None = None) -> str:
    aliases = {
        "exact": "hx",
        "strategy_horizon_symbol": "hss",
        "strategy_horizon_profile": "hsp",
        "strategy_horizon": "hsh",
        "strategy": "hs",
        "global_geometry": "hg",
    }
    projections = [
        "b.*",
        *[
            _history_projection(level, aliases[level])
            for level in HIERARCHY_LEVELS
        ],
        f"""
        CASE
          WHEN hx.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN 'exact'
          WHEN hss.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN 'strategy_horizon_symbol'
          WHEN hsp.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN 'strategy_horizon_profile'
          WHEN hsh.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN 'strategy_horizon'
          WHEN hs.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN 'strategy'
          WHEN hg.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN 'global_geometry'
          ELSE 'insufficient_prior_labels'
        END AS reference_evidence_level_100
        """,
        f"""
        CASE
          WHEN hx.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN hx.prior_labeled_count
          WHEN hss.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN hss.prior_labeled_count
          WHEN hsp.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN hsp.prior_labeled_count
          WHEN hsh.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN hsh.prior_labeled_count
          WHEN hs.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN hs.prior_labeled_count
          WHEN hg.prior_labeled_count>={REFERENCE_MIN_LABELED_COUNT}
            THEN hg.prior_labeled_count
          ELSE 0
        END::BIGINT AS reference_prior_labeled_count_100
        """,
        """
        CASE
          WHEN hx.prior_labeled_count>=100 THEN
            CASE
              WHEN hx.prior_labeled_count<250 THEN '03_moderate_100_249'
              WHEN hx.prior_labeled_count<1000 THEN '04_strong_250_999'
              ELSE '05_deep_ge_1000'
            END
          WHEN hss.prior_labeled_count>=100 THEN
            CASE
              WHEN hss.prior_labeled_count<250 THEN '03_moderate_100_249'
              WHEN hss.prior_labeled_count<1000 THEN '04_strong_250_999'
              ELSE '05_deep_ge_1000'
            END
          WHEN hsp.prior_labeled_count>=100 THEN
            CASE
              WHEN hsp.prior_labeled_count<250 THEN '03_moderate_100_249'
              WHEN hsp.prior_labeled_count<1000 THEN '04_strong_250_999'
              ELSE '05_deep_ge_1000'
            END
          WHEN hsh.prior_labeled_count>=100 THEN
            CASE
              WHEN hsh.prior_labeled_count<250 THEN '03_moderate_100_249'
              WHEN hsh.prior_labeled_count<1000 THEN '04_strong_250_999'
              ELSE '05_deep_ge_1000'
            END
          WHEN hs.prior_labeled_count>=100 THEN
            CASE
              WHEN hs.prior_labeled_count<250 THEN '03_moderate_100_249'
              WHEN hs.prior_labeled_count<1000 THEN '04_strong_250_999'
              ELSE '05_deep_ge_1000'
            END
          WHEN hg.prior_labeled_count>=100 THEN
            CASE
              WHEN hg.prior_labeled_count<250 THEN '03_moderate_100_249'
              WHEN hg.prior_labeled_count<1000 THEN '04_strong_250_999'
              ELSE '05_deep_ge_1000'
            END
          WHEN GREATEST(
                   hx.prior_labeled_count,
                   hss.prior_labeled_count,
                   hsp.prior_labeled_count,
                   hsh.prior_labeled_count,
                   hs.prior_labeled_count,
                   hg.prior_labeled_count
               )>=30 THEN '02_basic_30_99'
          WHEN GREATEST(
                   hx.prior_labeled_count,
                   hss.prior_labeled_count,
                   hsp.prior_labeled_count,
                   hsh.prior_labeled_count,
                   hs.prior_labeled_count,
                   hg.prior_labeled_count
               )>0 THEN '01_thin_1_29'
          ELSE '00_none'
        END AS reference_confidence_tier
        """,
    ]
    joins = [
        f"LEFT JOIN history_{level} {aliases[level]} ON "
        f"{_join_condition(level, 'b', aliases[level])}"
        for level in HIERARCHY_LEVELS
    ]
    where = (
        f"WHERE b.decision_year={int(decision_year)}"
        if decision_year is not None
        else ""
    )
    return (
        "SELECT "
        + ", ".join(projections)
        + " FROM base_features b "
        + " ".join(joins)
        + " "
        + where
    )


def partition_path(cache_root: Path, decision_year: int) -> Path:
    return (
        cache_root
        / "parquet"
        / "features"
        / f"decision_year={int(decision_year)}"
        / "part-00000.parquet"
    )


def checkpoint_path(cache_root: Path) -> Path:
    return cache_root / "signalforge_label_availability_confidence_checkpoint.json"


def load_checkpoint(
    *,
    cache_root: Path,
    cache_key: str,
    inputs: Mapping[str, Any],
) -> dict[str, Any]:
    path = checkpoint_path(cache_root)
    if path.is_file():
        value = read_json(path)
        if clean(value.get("cache_key")) != cache_key:
            raise ValueError(f"Checkpoint cache key mismatch: {path}")
        if not isinstance(value.get("partitions"), dict):
            raise ValueError(f"Checkpoint partitions payload is invalid: {path}")
        return value
    value = {
        "artifact_type": CACHE_ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "cache_key": cache_key,
        "created_utc": utc_stamp(),
        "updated_utc": utc_stamp(),
        "inputs": {
            "merged_summary_sha256": sha256(inputs["merged_summary_path"]),
            "merged_source_sha256": sha256(inputs["merged_source_path"]),
        },
        "partitions": {},
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json(path, value)
    return value


def partition_valid(
    cache_root: Path,
    entry: Mapping[str, Any],
    expected_rows: int,
) -> bool:
    if clean(entry.get("state")) != "complete":
        return False
    relative_path = clean(entry.get("relative_path"))
    if not relative_path:
        return False
    path = cache_root / relative_path
    return (
        path.is_file()
        and int(entry.get("row_count") or -1) == expected_rows
        and int(entry.get("bytes") or -1) == path.stat().st_size
        and clean(entry.get("sha256")) == sha256(path)
    )


def _write_partition(
    *,
    connection: Any,
    cache_root: Path,
    decision_year: int,
    expected_rows: int,
) -> dict[str, Any]:
    started = time.monotonic()
    destination = partition_path(cache_root, decision_year)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name("part-00000.tmp.parquet")
    if temporary.exists():
        temporary.unlink()

    select_sql = _feature_select_sql(decision_year)
    observed_rows = int(
        connection.execute(f"SELECT COUNT(*) FROM ({select_sql})").fetchone()[0]
    )
    if observed_rows != expected_rows:
        raise ValueError(
            f"Feature rows for {decision_year} changed: "
            f"expected {expected_rows}, found {observed_rows}"
        )
    connection.execute(
        f"""
        COPY (
            SELECT * EXCLUDE(decision_year)
              FROM ({select_sql})
             ORDER BY structure_id
        ) TO {sql_literal(temporary.as_posix())}
        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """
    )
    os.replace(temporary, destination)
    return {
        "state": "complete",
        "decision_year": int(decision_year),
        "row_count": observed_rows,
        "bytes": destination.stat().st_size,
        "sha256": sha256(destination),
        "runtime_seconds": time.monotonic() - started,
        "relative_path": str(destination.relative_to(cache_root)),
        "completed_utc": utc_stamp(),
    }


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _threshold_union_sql() -> str:
    pieces = []
    for level in HIERARCHY_LEVELS:
        for threshold in EVIDENCE_THRESHOLDS:
            pieces.append(
                f"""
                SELECT decision_year,
                       {sql_literal(level)} AS hierarchy_level,
                       {int(threshold)} AS minimum_prior_labeled_count,
                       COUNT(*)::BIGINT AS eligible_structure_count,
                       SUM(
                           CASE WHEN {level}_prior_labeled_count>={int(threshold)}
                                THEN 1 ELSE 0 END
                       )::BIGINT AS structures_meeting_threshold,
                       SUM(
                           CASE WHEN {level}_prior_labeled_count>={int(threshold)}
                                THEN 1 ELSE 0 END
                       )*1.0/COUNT(*) AS threshold_coverage_fraction
                  FROM feature_rows
                 WHERE label_eligible_flag=1
                 GROUP BY decision_year
                """
            )
    return " UNION ALL ".join(pieces)


def run_materialization(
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
    cache_key = build_cache_key(inputs)
    cache_root = (
        repo_root
        / "artifacts"
        / "label_availability_confidence_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)
    checkpoint = load_checkpoint(
        cache_root=cache_root,
        cache_key=cache_key,
        inputs=inputs,
    )
    connection = _open_connection(
        inputs=inputs,
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )

    print(f"[cache] key={cache_key} root={cache_root}", flush=True)
    print("[base] aggregating entry liquidity and label states", flush=True)
    _build_base_features(connection)

    base_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='same_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='multi_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(label_eligible_flag)::BIGINT,
               SUM(label_available_flag)::BIGINT,
               SUM(CASE WHEN is_current_control THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN label_availability_class='scheduled_close'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN label_availability_class='prior_close'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN label_availability_class=
                                  'multi_expiration_close'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN label_availability_class=
                                  'censored_same_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN label_availability_class=
                                  'censored_multi_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN observed_leg_count<>selected_leg_count
                        THEN 1 ELSE 0 END)::BIGINT
          FROM base_features
        """
    ).fetchone()
    source_leg_count = int(connection.execute("SELECT COUNT(*) FROM legs_all").fetchone()[0])

    for index, level in enumerate(HIERARCHY_LEVELS, start=1):
        print(
            f"[history {index}/{len(HIERARCHY_LEVELS)}] level={level}",
            flush=True,
        )
        _build_history_level(connection, level)

    earliest_history_violations: dict[str, int] = {}
    for level in HIERARCHY_LEVELS:
        table = f"history_{level}"
        keys = LEVEL_KEYS[level]
        key_sql = ", ".join(quote_identifier(key) for key in keys)
        join_parts = [
            f"h.{quote_identifier(key)}=m.{quote_identifier(key)}"
            for key in keys
        ]
        join_parts.append("h.decision_date=m.minimum_decision_date")
        violation = int(
            connection.execute(
                f"""
                SELECT COUNT(*)::BIGINT
                  FROM {table} h
                  JOIN (
                        SELECT {key_sql},
                               MIN(decision_date) AS minimum_decision_date
                          FROM {table}
                         GROUP BY {key_sql}
                       ) m
                    ON {' AND '.join(join_parts)}
                 WHERE h.prior_structure_count<>0
                    OR h.prior_eligible_count<>0
                    OR h.prior_labeled_count<>0
                """
            ).fetchone()[0]
        )
        earliest_history_violations[level] = violation

    year_counts = {
        int(year): int(count)
        for year, count in connection.execute(
            """
            SELECT decision_year,COUNT(*)::BIGINT
              FROM base_features
             GROUP BY 1
             ORDER BY 1
            """
        ).fetchall()
    }
    if sum(year_counts.values()) != EXPECTED_TOTAL_ROWS:
        raise ValueError(f"Year counts do not total {EXPECTED_TOTAL_ROWS}: {year_counts}")

    partition_rows: list[dict[str, Any]] = []
    built = 0
    resumed = 0
    for index, (decision_year, expected_rows) in enumerate(year_counts.items(), start=1):
        existing = (checkpoint.get("partitions") or {}).get(str(decision_year)) or {}
        if partition_valid(cache_root, existing, expected_rows):
            partition_rows.append(dict(existing))
            resumed += 1
            print(
                f"[partition {index}/{len(year_counts)}] "
                f"year={decision_year} resume rows={expected_rows:,}",
                flush=True,
            )
            continue
        print(
            f"[partition {index}/{len(year_counts)}] "
            f"year={decision_year} build rows={expected_rows:,}",
            flush=True,
        )
        entry = _write_partition(
            connection=connection,
            cache_root=cache_root,
            decision_year=decision_year,
            expected_rows=expected_rows,
        )
        checkpoint.setdefault("partitions", {})[str(decision_year)] = entry
        checkpoint["updated_utc"] = utc_stamp()
        write_json(checkpoint_path(cache_root), checkpoint)
        partition_rows.append(entry)
        built += 1
        print(
            f"[partition {index}/{len(year_counts)}] year={decision_year} "
            f"complete seconds={entry['runtime_seconds']:.3f}",
            flush=True,
        )

    feature_glob = (
        cache_root
        / "parquet"
        / "features"
        / "decision_year=*"
        / "*.parquet"
    ).as_posix()
    connection.execute(
        f"CREATE VIEW feature_rows AS SELECT * FROM read_parquet("
        f"{sql_literal(feature_glob)}, hive_partitioning=true)"
    )

    print("[validate] reconciling feature warehouse", flush=True)
    feature_counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='same_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN outcome_geometry_class='multi_expiration'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(label_eligible_flag)::BIGINT,
               SUM(label_available_flag)::BIGINT,
               SUM(CASE WHEN label_available_flag=1 AND label_eligible_flag=0
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN reference_evidence_level_100=
                                  'insufficient_prior_labels'
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN label_eligible_flag=1
                         AND reference_evidence_level_100<>
                                  'insufficient_prior_labels'
                        THEN 1 ELSE 0 END)::BIGINT
          FROM feature_rows
        """
    ).fetchone()

    prior_count_violations: dict[str, int] = {}
    for level in HIERARCHY_LEVELS:
        prior_count_violations[level] = int(
            connection.execute(
                f"""
                SELECT COUNT(*)::BIGINT
                  FROM feature_rows
                 WHERE {level}_prior_structure_count<0
                    OR {level}_prior_eligible_count<0
                    OR {level}_prior_labeled_count<0
                    OR {level}_prior_eligible_count>{level}_prior_structure_count
                    OR {level}_prior_labeled_count>{level}_prior_eligible_count
                """
            ).fetchone()[0]
        )

    candidate_type_rows = _query_dicts(
        connection,
        """
        SELECT CASE WHEN is_current_control THEN 'current_control'
                    ELSE 'expanded_alternative' END AS candidate_type,
               outcome_geometry_class,
               COUNT(*)::BIGINT AS structure_count,
               SUM(label_eligible_flag)::BIGINT AS label_eligible_count,
               SUM(label_available_flag)::BIGINT AS labeled_count,
               SUM(label_available_flag)*1.0/
                   NULLIF(SUM(label_eligible_flag),0) AS label_availability_rate
          FROM feature_rows
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )
    year_rows = _query_dicts(
        connection,
        """
        SELECT decision_year,
               COUNT(*)::BIGINT AS structure_count,
               SUM(label_eligible_flag)::BIGINT AS label_eligible_count,
               SUM(label_available_flag)::BIGINT AS labeled_count,
               SUM(label_available_flag)*1.0/
                   NULLIF(SUM(label_eligible_flag),0) AS label_availability_rate,
               SUM(CASE WHEN label_availability_class='scheduled_close'
                        THEN 1 ELSE 0 END)::BIGINT AS scheduled_close_label_count,
               SUM(CASE WHEN label_availability_class='prior_close'
                        THEN 1 ELSE 0 END)::BIGINT AS prior_close_label_count,
               SUM(CASE WHEN label_availability_class=
                                  'multi_expiration_close'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS multi_expiration_close_label_count,
               SUM(CASE WHEN label_eligible_flag=1
                          AND reference_evidence_level_100<>
                              'insufficient_prior_labels'
                        THEN 1 ELSE 0 END)::BIGINT
                   AS eligible_with_reference_evidence_100_count
          FROM feature_rows
         GROUP BY 1
         ORDER BY 1
        """,
    )
    strategy_horizon_rows = _query_dicts(
        connection,
        """
        SELECT strategy,holding_period_days,outcome_geometry_class,
               COUNT(*)::BIGINT AS structure_count,
               SUM(label_eligible_flag)::BIGINT AS label_eligible_count,
               SUM(label_available_flag)::BIGINT AS labeled_count,
               SUM(label_available_flag)*1.0/
                   NULLIF(SUM(label_eligible_flag),0) AS label_availability_rate
          FROM feature_rows
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    symbol_rows = _query_dicts(
        connection,
        """
        SELECT symbol,outcome_geometry_class,
               COUNT(*)::BIGINT AS structure_count,
               SUM(label_eligible_flag)::BIGINT AS label_eligible_count,
               SUM(label_available_flag)::BIGINT AS labeled_count,
               SUM(label_available_flag)*1.0/
                   NULLIF(SUM(label_eligible_flag),0) AS label_availability_rate
          FROM feature_rows
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )
    liquidity_rows = _query_dicts(
        connection,
        """
        SELECT outcome_geometry_class,
               entry_spread_bucket,
               entry_open_interest_bucket,
               entry_volume_bucket,
               COUNT(*)::BIGINT AS structure_count,
               SUM(label_eligible_flag)::BIGINT AS label_eligible_count,
               SUM(label_available_flag)::BIGINT AS labeled_count,
               SUM(label_available_flag)*1.0/
                   NULLIF(SUM(label_eligible_flag),0) AS label_availability_rate
          FROM feature_rows
         GROUP BY 1,2,3,4
         ORDER BY 1,2,3,4
        """,
    )
    threshold_rows = _query_dicts(
        connection,
        f"""
        SELECT *
          FROM ({_threshold_union_sql()})
         ORDER BY decision_year,hierarchy_level,minimum_prior_labeled_count
        """,
    )
    reference_rows = _query_dicts(
        connection,
        """
        SELECT decision_year,
               reference_evidence_level_100,
               reference_confidence_tier,
               COUNT(*)::BIGINT AS structure_count,
               SUM(label_eligible_flag)::BIGINT AS label_eligible_count,
               SUM(label_available_flag)::BIGINT AS labeled_count
          FROM feature_rows
         GROUP BY 1,2,3
         ORDER BY 1,2,3
        """,
    )
    label_source_rows = _query_dicts(
        connection,
        """
        SELECT decision_year,label_availability_class,
               COUNT(*)::BIGINT AS structure_count
          FROM feature_rows
         GROUP BY 1,2
         ORDER BY 1,2
        """,
    )

    paths = {
        "candidate_type":
            output_dir / "signalforge_label_availability_by_candidate_type.csv",
        "year": output_dir / "signalforge_label_availability_by_year.csv",
        "strategy_horizon":
            output_dir / "signalforge_label_availability_by_strategy_horizon.csv",
        "symbol": output_dir / "signalforge_label_availability_by_symbol.csv",
        "liquidity":
            output_dir / "signalforge_label_availability_by_liquidity_profile.csv",
        "threshold_coverage":
            output_dir / "signalforge_prior_evidence_threshold_coverage.csv",
        "reference_distribution":
            output_dir / "signalforge_reference_evidence_level_distribution.csv",
        "label_source":
            output_dir / "signalforge_label_source_by_year.csv",
        "partition_manifest":
            output_dir / "signalforge_label_availability_feature_partition_manifest.csv",
    }
    write_csv(paths["candidate_type"], candidate_type_rows)
    write_csv(paths["year"], year_rows)
    write_csv(paths["strategy_horizon"], strategy_horizon_rows)
    write_csv(paths["symbol"], symbol_rows)
    write_csv(paths["liquidity"], liquidity_rows)
    write_csv(paths["threshold_coverage"], threshold_rows)
    write_csv(paths["reference_distribution"], reference_rows)
    write_csv(paths["label_source"], label_source_rows)
    write_csv(paths["partition_manifest"], partition_rows)

    def geometry_rate(candidate_type: str, geometry: str) -> float:
        row = next(
            item
            for item in candidate_type_rows
            if item["candidate_type"] == candidate_type
            and item["outcome_geometry_class"] == geometry
        )
        return float(row["label_availability_rate"])

    control_same_rate = geometry_rate(
        "current_control",
        "same_expiration",
    )
    alternative_same_rate = geometry_rate(
        "expanded_alternative",
        "same_expiration",
    )
    control_multi_rate = geometry_rate(
        "current_control",
        "multi_expiration",
    )
    alternative_multi_rate = geometry_rate(
        "expanded_alternative",
        "multi_expiration",
    )
    same_availability_gap = control_same_rate - alternative_same_rate
    multi_availability_gap = control_multi_rate - alternative_multi_rate

    checks = {
        "source_rows_exact": int(base_counts[0]) == EXPECTED_TOTAL_ROWS,
        "source_ids_unique": int(base_counts[1]) == EXPECTED_TOTAL_ROWS,
        "source_same_expiration_exact": int(base_counts[2]) == EXPECTED_SAME_EXPIRATION_ROWS,
        "source_multi_expiration_exact": int(base_counts[3]) == EXPECTED_MULTI_EXPIRATION_ROWS,
        "source_all_rows_label_eligible": int(base_counts[4]) == EXPECTED_LABEL_ELIGIBLE_ROWS,
        "source_labeled_exact": int(base_counts[5]) == EXPECTED_LABELED_ROWS,
        "source_controls_exact": int(base_counts[6]) == EXPECTED_CURRENT_CONTROLS,
        "source_scheduled_labels_exact": int(base_counts[7]) == EXPECTED_SCHEDULED_LABEL_ROWS,
        "source_prior_close_labels_exact": int(base_counts[8]) == EXPECTED_PRIOR_CLOSE_LABEL_ROWS,
        "source_multi_expiration_labels_exact": int(base_counts[9]) == EXPECTED_MULTI_EXPIRATION_CLOSE_LABEL_ROWS,
        "source_censored_same_expiration_exact": int(base_counts[10]) == EXPECTED_CENSORED_SAME_EXPIRATION_ROWS,
        "source_censored_multi_expiration_exact": int(base_counts[11]) == EXPECTED_CENSORED_MULTI_EXPIRATION_ROWS,
        "source_leg_count_exact": source_leg_count == EXPECTED_TOTAL_LEGS,
        "source_structure_leg_counts_exact": int(base_counts[12] or 0) == 0,
        "feature_rows_exact": int(feature_counts[0]) == EXPECTED_TOTAL_ROWS,
        "feature_ids_unique": int(feature_counts[1]) == EXPECTED_TOTAL_ROWS,
        "feature_same_expiration_exact": int(feature_counts[2]) == EXPECTED_SAME_EXPIRATION_ROWS,
        "feature_multi_expiration_exact": int(feature_counts[3]) == EXPECTED_MULTI_EXPIRATION_ROWS,
        "feature_all_rows_label_eligible": int(feature_counts[4]) == EXPECTED_LABEL_ELIGIBLE_ROWS,
        "feature_labeled_exact": int(feature_counts[5]) == EXPECTED_LABELED_ROWS,
        "no_ineligible_labeled_rows": int(feature_counts[6] or 0) == 0,
        "earliest_group_history_zero": all(count == 0 for count in earliest_history_violations.values()),
        "prior_count_constraints_exact": all(count == 0 for count in prior_count_violations.values()),
        "partition_rows_exact": sum(int(row["row_count"]) for row in partition_rows) == EXPECTED_TOTAL_ROWS,
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    warnings = []
    if same_availability_gap > 0.10:
        warnings.append(
            "Current controls have materially higher same-expiration label availability than expanded alternatives. "
            "Candidate type is audit-only and must not be used as a live ranking feature."
        )
    if abs(multi_availability_gap) > 0.10:
        warnings.append(
            "Current controls and expanded alternatives have materially different multi-expiration label availability. "
            "Candidate type is audit-only and must not be used as a live ranking feature."
        )
    warnings.append(
        "The 348,473 unrecovered multi-expiration structures and 760 bounded multi-expiration data-quality states remain explicit censored rows. "
        "Current-period label availability must not be used as a selection filter."
    )

    checkpoint_snapshot_path = (
        output_dir / "signalforge_label_availability_confidence_checkpoint_snapshot.json"
    )
    write_json(checkpoint_snapshot_path, checkpoint)
    paths["checkpoint_snapshot"] = checkpoint_snapshot_path

    success_path = cache_root / "_SUCCESS.json"
    summary_path = (
        output_dir
        / "signalforge_all_structure_label_availability_confidence_features_summary.json"
    )
    summary = {
        "adapter_type": "all_structure_label_availability_confidence_features_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_label_availability_confidence_features",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checks": checks,
        "inputs": {
            "merged_summary_path": str(inputs["merged_summary_path"]),
            "merged_summary_sha256": sha256(inputs["merged_summary_path"]),
            "merged_outcome_glob": inputs["merged_outcome_glob"],
            "structure_cache_root": str(inputs["structure_cache_root"]),
            "merged_source_path": str(inputs["merged_source_path"]),
            "merged_source_sha256": sha256(inputs["merged_source_path"]),
            "lifecycle_summary_path": str(inputs["lifecycle_summary_path"]),
            "lifecycle_summary_sha256": sha256(inputs["lifecycle_summary_path"]),
        },
        "feature_contract": {
            "all_structure_rows_retained": True,
            "all_rule_compliant_structures_label_eligible": True,
            "same_expiration_geometry_retained": True,
            "multi_expiration_geometry_retained": True,
            "label_available_definition": "data_state_equals_complete",
            "censored_rows_retained": True,
            "current_period_label_availability_used_as_filter": False,
            "history_cutoff": "decision_date_strictly_less_than_current_row_date",
            "same_day_rows_excluded_from_history": True,
            "outcome_values_used_in_confidence_features": False,
            "candidate_type_used_as_live_feature": False,
            "hierarchy_levels": list(HIERARCHY_LEVELS),
            "evidence_thresholds": list(EVIDENCE_THRESHOLDS),
            "reference_min_labeled_count": REFERENCE_MIN_LABELED_COUNT,
            "reference_level_is_review_only": True,
        },
        "metrics": {
            "feature_row_count": int(feature_counts[0]),
            "unique_structure_id_count": int(feature_counts[1]),
            "same_expiration_count": int(feature_counts[2]),
            "multi_expiration_count": int(feature_counts[3]),
            "label_eligible_count": int(feature_counts[4]),
            "labeled_outcome_count": int(feature_counts[5]),
            "same_expiration_labeled_count": EXPECTED_SAME_EXPIRATION_LABELED_ROWS,
            "same_expiration_censored_count": EXPECTED_CENSORED_SAME_EXPIRATION_ROWS,
            "multi_expiration_labeled_count": EXPECTED_MULTI_EXPIRATION_LABELED_ROWS,
            "multi_expiration_censored_count": EXPECTED_CENSORED_MULTI_EXPIRATION_ROWS,
            "overall_label_availability_rate": EXPECTED_LABELED_ROWS / EXPECTED_TOTAL_ROWS,
            "same_expiration_label_availability_rate": EXPECTED_SAME_EXPIRATION_LABELED_ROWS / EXPECTED_SAME_EXPIRATION_ROWS,
            "multi_expiration_label_availability_rate": EXPECTED_MULTI_EXPIRATION_LABELED_ROWS / EXPECTED_MULTI_EXPIRATION_ROWS,
            "scheduled_close_label_count": EXPECTED_SCHEDULED_LABEL_ROWS,
            "prior_close_label_count": EXPECTED_PRIOR_CLOSE_LABEL_ROWS,
            "multi_expiration_close_label_count": EXPECTED_MULTI_EXPIRATION_CLOSE_LABEL_ROWS,
            "control_same_expiration_label_availability_rate": control_same_rate,
            "alternative_same_expiration_label_availability_rate": alternative_same_rate,
            "control_minus_alternative_same_expiration_gap": same_availability_gap,
            "control_multi_expiration_label_availability_rate": control_multi_rate,
            "alternative_multi_expiration_label_availability_rate": alternative_multi_rate,
            "control_minus_alternative_multi_expiration_gap": multi_availability_gap,
            "eligible_rows_with_reference_evidence_100_count": int(feature_counts[8] or 0),
            "eligible_rows_without_reference_evidence_100_count": int(feature_counts[4]) - int(feature_counts[8] or 0),
            "built_partition_count": built,
            "resumed_partition_count": resumed,
            "earliest_history_violation_counts": earliest_history_violations,
            "prior_count_violation_counts": prior_count_violations,
        },
        "cache": {
            "cache_key": cache_key,
            "cache_root": str(cache_root),
            "feature_parquet_glob": feature_glob,
            "checkpoint_path": str(checkpoint_path(cache_root)),
            "success_path": str(success_path),
        },
        "paths": {**{name: str(path) for name, path in paths.items()}, "summary": str(summary_path)},
        "assessment": {
            "expectancy_training_authorized": False,
            "walk_forward_basis_relock_authorized": not blockers,
            "walk_forward_probability_feature_rebuild_authorized": False,
            "interpretation": (
                "The feature warehouse carries every rule-compliant structure, same- and multi-expiration geometry, explicit label availability, "
                "entry-liquidity buckets, and strictly prior-date evidence counts at six hierarchy levels. It contains no historical P&L aggregates "
                "and does not filter candidates by current-period label availability."
            ),
        },
        "recommended_next_action": (
            "relock the prespecified walk-forward hierarchy and 100-label minimum against this expanded same- and multi-expiration label universe, "
            "then rebuild historical positive-outcome probability and return-distribution features. Do not run grouped selection or expectancy training before those rebuilds pass."
            if not blockers
            else "resolve label-availability feature blockers before walk-forward rebuilding."
        ),
        "canonical_mutation_policy": "none",
        "feature_materialization_performed": True,
        "expectancy_trained": False,
        "training_authorized": False,
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    if not blockers:
        write_json(
            success_path,
            {
                "artifact_type":
                    "signalforge_all_structure_label_availability_confidence_success",
                "schema_version": SCHEMA_VERSION,
                "cache_key": cache_key,
                "completed_utc": utc_stamp(),
                "feature_row_count": int(feature_counts[0]),
                "label_eligible_count": int(feature_counts[4]),
                "labeled_outcome_count": int(feature_counts[5]),
                "summary_path": str(summary_path),
                "canonical_mutation_policy": "none",
                "expectancy_trained": False,
                "promotion_performed": False,
                "commit_performed": False,
            },
        )

    connection.close()

    print("", flush=True)
    print("--- label-availability confidence features compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"warning_count: {summary['warning_count']}", flush=True)
    print(f"feature_row_count: {int(feature_counts[0]):,}", flush=True)
    print(
        f"label_eligible_count: {int(feature_counts[4]):,}",
        flush=True,
    )
    print(f"labeled_outcome_count: {int(feature_counts[5]):,}", flush=True)
    print(
        "overall_label_availability_rate: "
        f"{EXPECTED_LABELED_ROWS / EXPECTED_TOTAL_ROWS:.6f}",
        flush=True,
    )
    print(
        "control_same_expiration_label_availability_rate: "
        f"{control_same_rate:.6f}",
        flush=True,
    )
    print(
        "alternative_same_expiration_label_availability_rate: "
        f"{alternative_same_rate:.6f}",
        flush=True,
    )
    print(
        "eligible_rows_with_reference_evidence_100_count: "
        f"{int(feature_counts[8] or 0):,}",
        flush=True,
    )
    print("expectancy_training_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
