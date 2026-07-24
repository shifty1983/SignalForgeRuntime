from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "signalforge_all_structure_prior_close_policy_decision_grid_audit.v1"
ARTIFACT_TYPE = "signalforge_all_structure_prior_close_policy_decision_grid_audit"

EXPECTED_RESIDUAL_ROWS = 2_346_562
EXPECTED_CURRENT_COMPLETE_ROWS = 2_588_664
EXPECTED_SAME_EXPIRATION_ROWS = 4_935_443
EXPECTED_PRIOR_AUDIT_SOURCE_SHA256 = "e404af18d3bfab6e80c4a9c8bf9eb1b90e2b07e7c49ef3551819e4dc6307467c"

CALENDAR_CAPS = (1, 3, 5, 10, 15)
SHORTFALL_CAPS = (0.10, 0.15, 0.20, 0.25, 1.0 / 3.0, 0.50, 1.00)
REFERENCE_CALENDAR_CAP = 5
REFERENCE_SHORTFALL_CAP = 0.20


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


def policy_id(calendar_cap: int, shortfall_cap: float) -> str:
    basis_points = int(round(shortfall_cap * 10_000))
    return f"prior_close_c{calendar_cap:02d}_s{basis_points:04d}"


def _latest_ready(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    filename = "signalforge_all_structure_prior_common_date_recovery_audit_summary.json"
    paths = sorted(
        repo_root.joinpath("artifacts").rglob(filename),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in paths:
        try:
            value = read_json(path)
        except Exception:
            continue
        metrics = value.get("metrics") or {}
        cache = value.get("cache") or {}
        source_path = Path(clean((value.get("inputs") or {}).get("residual_source_path")))
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and int(metrics.get("residual_structure_count") or 0) == EXPECTED_RESIDUAL_ROWS
            and clean(cache.get("prior_recovery_parquet_glob"))
            and source_path.is_file()
        ):
            return path, value
    raise FileNotFoundError(f"No ready {filename} satisfying the required contract was found.")


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_ready(repo_root)
    recovery_glob = clean((summary.get("cache") or {}).get("prior_recovery_parquet_glob"))
    prior_source_path = Path(
        clean((summary.get("inputs") or {}).get("residual_source_path"))
    )
    # The installed prior-common-date audit itself is a stronger code contract.
    installed_prior_source = (
        repo_root
        / "src"
        / "signalforge"
        / "backtesting"
        / "all_structure_prior_common_date_recovery_audit.py"
    )
    if not installed_prior_source.is_file():
        raise FileNotFoundError(f"Installed prior audit source is missing: {installed_prior_source}")
    installed_hash = sha256(installed_prior_source)
    if installed_hash != EXPECTED_PRIOR_AUDIT_SOURCE_SHA256:
        raise ValueError(
            "Installed prior-common-date audit source changed: "
            f"expected {EXPECTED_PRIOR_AUDIT_SOURCE_SHA256}, found {installed_hash}"
        )
    return {
        "prior_summary_path": summary_path,
        "prior_summary": summary,
        "prior_recovery_glob": recovery_glob.replace("\\", "/"),
        "installed_prior_source": installed_prior_source,
        "residual_source_path": prior_source_path,
    }


def _query_dicts(connection: Any, sql: str) -> list[dict[str, Any]]:
    cursor = connection.execute(sql)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _policy_values_sql() -> str:
    rows = []
    for calendar_cap in CALENDAR_CAPS:
        for shortfall_cap in SHORTFALL_CAPS:
            rows.append(
                "("
                + ",".join(
                    [
                        sql_literal(policy_id(calendar_cap, shortfall_cap)),
                        str(int(calendar_cap)),
                        repr(float(shortfall_cap)),
                        "TRUE"
                        if (
                            calendar_cap == REFERENCE_CALENDAR_CAP
                            and abs(shortfall_cap - REFERENCE_SHORTFALL_CAP) < 1e-12
                        )
                        else "FALSE",
                    ]
                )
                + ")"
            )
    return ",".join(rows)


def run_audit(
    *,
    repo_root: Path,
    output_dir: Path,
    threads: int = 4,
    memory_limit: str = "8GB",
) -> dict[str, Any]:
    import duckdb

    started = time.monotonic()
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs = discover_inputs(repo_root)

    connection = duckdb.connect()
    connection.execute(f"PRAGMA threads={int(threads)}")
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(f"PRAGMA memory_limit={sql_literal(memory_limit)}")
    connection.execute(
        f"CREATE VIEW prior_recovery AS SELECT * FROM read_parquet("
        f"{sql_literal(inputs['prior_recovery_glob'])}, hive_partitioning=true)"
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE policies AS
        SELECT *
          FROM (VALUES {_policy_values_sql()}) AS policy_values(
               policy_id,
               max_prior_calendar_days,
               max_holding_shortfall_fraction,
               is_reference_candidate
          )
        """
    )

    counts = connection.execute(
        """
        SELECT COUNT(*)::BIGINT,
               COUNT(DISTINCT structure_id)::BIGINT,
               SUM(CASE WHEN latest_prior_common_layer_date IS NOT NULL
                        THEN 1 ELSE 0 END)::BIGINT,
               SUM(CASE WHEN latest_prior_common_layer_date IS NULL
                        THEN 1 ELSE 0 END)::BIGINT
          FROM prior_recovery
        """
    ).fetchone()

    connection.execute(
        """
        CREATE TEMP TABLE policy_eligibility AS
        SELECT p.policy_id,
               p.max_prior_calendar_days,
               p.max_holding_shortfall_fraction,
               p.is_reference_candidate,
               r.structure_id,
               r.is_current_control,
               r.decision_year,
               r.strategy,
               r.holding_period_days,
               r.primary_reason,
               r.selected_leg_count,
               r.prior_calendar_days,
               r.realized_holding_calendar_days,
               r.holding_period_shortfall_fraction,
               CASE
                 WHEN r.latest_prior_common_layer_date IS NOT NULL
                  AND r.prior_calendar_days<=p.max_prior_calendar_days
                  AND r.holding_period_shortfall_fraction<=p.max_holding_shortfall_fraction
                 THEN 1 ELSE 0
               END AS eligible_flag
          FROM policies p
          CROSS JOIN prior_recovery r
        """
    )

    grid = _query_dicts(
        connection,
        f"""
        SELECT policy_id,max_prior_calendar_days,max_holding_shortfall_fraction,
               is_reference_candidate,
               COUNT(*)::BIGINT AS residual_structure_count,
               SUM(eligible_flag)::BIGINT AS recoverable_structure_count,
               COUNT(*)-SUM(eligible_flag) AS remaining_residual_structure_count,
               SUM(eligible_flag)*1.0/COUNT(*) AS residual_recovery_fraction,
               ({EXPECTED_CURRENT_COMPLETE_ROWS}+SUM(eligible_flag))*1.0/
                   {EXPECTED_SAME_EXPIRATION_ROWS} AS projected_same_expiration_completion_fraction,
               MEDIAN(CASE WHEN eligible_flag=1 THEN prior_calendar_days END)
                   AS median_prior_calendar_days,
               quantile_cont(CASE WHEN eligible_flag=1 THEN prior_calendar_days END,0.90)
                   AS p90_prior_calendar_days,
               MEDIAN(CASE WHEN eligible_flag=1 THEN holding_period_shortfall_fraction END)
                   AS median_holding_shortfall_fraction,
               quantile_cont(
                   CASE WHEN eligible_flag=1 THEN holding_period_shortfall_fraction END,0.90
               ) AS p90_holding_shortfall_fraction,
               MEDIAN(CASE WHEN eligible_flag=1 THEN realized_holding_calendar_days END)
                   AS median_realized_holding_calendar_days,
               SUM(CASE WHEN eligible_flag=1 AND is_current_control THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_current_control_count,
               SUM(CASE WHEN eligible_flag=1 AND NOT is_current_control THEN 1 ELSE 0 END)::BIGINT
                   AS recoverable_alternative_count
          FROM policy_eligibility
         GROUP BY 1,2,3,4
         ORDER BY max_prior_calendar_days,max_holding_shortfall_fraction
        """,
    )

    by_candidate_type = _query_dicts(
        connection,
        """
        SELECT policy_id,max_prior_calendar_days,max_holding_shortfall_fraction,
               CASE WHEN is_current_control THEN 'current_control'
                    ELSE 'expanded_alternative' END AS candidate_type,
               COUNT(*)::BIGINT AS residual_structure_count,
               SUM(eligible_flag)::BIGINT AS recoverable_structure_count,
               SUM(eligible_flag)*1.0/COUNT(*) AS recovery_fraction
          FROM policy_eligibility
         GROUP BY 1,2,3,4
         ORDER BY 2,3,4
        """,
    )

    by_strategy_horizon = _query_dicts(
        connection,
        """
        SELECT policy_id,max_prior_calendar_days,max_holding_shortfall_fraction,
               strategy,holding_period_days,
               COUNT(*)::BIGINT AS residual_structure_count,
               SUM(eligible_flag)::BIGINT AS recoverable_structure_count,
               SUM(eligible_flag)*1.0/COUNT(*) AS recovery_fraction,
               MEDIAN(CASE WHEN eligible_flag=1 THEN prior_calendar_days END)
                   AS median_prior_calendar_days,
               MEDIAN(CASE WHEN eligible_flag=1 THEN holding_period_shortfall_fraction END)
                   AS median_holding_shortfall_fraction
          FROM policy_eligibility
         GROUP BY 1,2,3,4,5
         ORDER BY 2,3,4,5
        """,
    )

    by_year = _query_dicts(
        connection,
        """
        SELECT policy_id,max_prior_calendar_days,max_holding_shortfall_fraction,
               decision_year,
               COUNT(*)::BIGINT AS residual_structure_count,
               SUM(eligible_flag)::BIGINT AS recoverable_structure_count,
               SUM(eligible_flag)*1.0/COUNT(*) AS recovery_fraction
          FROM policy_eligibility
         GROUP BY 1,2,3,4
         ORDER BY 2,3,4
        """,
    )

    by_reason = _query_dicts(
        connection,
        """
        SELECT policy_id,max_prior_calendar_days,max_holding_shortfall_fraction,
               primary_reason,
               COUNT(*)::BIGINT AS residual_structure_count,
               SUM(eligible_flag)::BIGINT AS recoverable_structure_count,
               SUM(eligible_flag)*1.0/COUNT(*) AS recovery_fraction
          FROM policy_eligibility
         GROUP BY 1,2,3,4
         ORDER BY 2,3,4
        """,
    )

    reference = next(
        row
        for row in grid
        if bool(row.get("is_reference_candidate"))
    )

    # Conservative frontier: for each shortfall cap, retain the smallest calendar cap
    # that reaches at least 95% of that shortfall cap's maximum possible recovery.
    frontier: list[dict[str, Any]] = []
    for shortfall_cap in SHORTFALL_CAPS:
        subset = [
            row
            for row in grid
            if abs(float(row["max_holding_shortfall_fraction"]) - shortfall_cap) < 1e-12
        ]
        maximum = max(int(row["recoverable_structure_count"]) for row in subset)
        threshold = maximum * 0.95
        chosen = next(
            row
            for row in sorted(subset, key=lambda item: int(item["max_prior_calendar_days"]))
            if int(row["recoverable_structure_count"]) >= threshold
        )
        frontier.append(
            {
                **chosen,
                "maximum_recovery_at_shortfall_cap": maximum,
                "frontier_rule": (
                    "smallest calendar cap reaching at least 95% of maximum recovery "
                    "available at the same holding-period shortfall cap"
                ),
            }
        )

    paths = {
        "policy_grid": output_dir / "signalforge_prior_close_policy_decision_grid.csv",
        "candidate_type": output_dir / "signalforge_prior_close_policy_by_candidate_type.csv",
        "strategy_horizon": output_dir / "signalforge_prior_close_policy_by_strategy_horizon.csv",
        "year": output_dir / "signalforge_prior_close_policy_by_year.csv",
        "reason": output_dir / "signalforge_prior_close_policy_by_residual_reason.csv",
        "frontier": output_dir / "signalforge_prior_close_policy_conservative_frontier.csv",
    }
    write_csv(paths["policy_grid"], grid)
    write_csv(paths["candidate_type"], by_candidate_type)
    write_csv(paths["strategy_horizon"], by_strategy_horizon)
    write_csv(paths["year"], by_year)
    write_csv(paths["reason"], by_reason)
    write_csv(paths["frontier"], frontier)

    checks = {
        "residual_row_count_exact": int(counts[0]) == EXPECTED_RESIDUAL_ROWS,
        "unique_structure_id_count_exact": int(counts[1]) == EXPECTED_RESIDUAL_ROWS,
        "policy_count_exact": len(grid) == len(CALENDAR_CAPS) * len(SHORTFALL_CAPS),
        "reference_candidate_present": bool(reference),
        "reference_candidate_preserves_at_least_80_percent_holding_period": (
            float(reference["max_holding_shortfall_fraction"]) <= 0.20
        ),
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
        "promotion_not_performed": True,
    }
    blockers = [key for key, value in checks.items() if not value]

    summary_path = (
        output_dir
        / "signalforge_all_structure_prior_close_policy_decision_grid_audit_summary.json"
    )
    summary = {
        "adapter_type": "all_structure_prior_close_policy_decision_grid_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "contract": "all_structure_prior_close_policy_decision_grid_audit",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "prior_summary_path": str(inputs["prior_summary_path"]),
            "prior_summary_sha256": sha256(inputs["prior_summary_path"]),
            "prior_recovery_parquet_glob": inputs["prior_recovery_glob"],
            "installed_prior_source": str(inputs["installed_prior_source"]),
            "installed_prior_source_sha256": sha256(inputs["installed_prior_source"]),
        },
        "policy_grid_contract": {
            "calendar_caps_days": list(CALENDAR_CAPS),
            "holding_period_shortfall_caps": list(SHORTFALL_CAPS),
            "one_common_date_for_all_legs": True,
            "same_source_layer_required": True,
            "decision_date_excluded": True,
            "target_date_excluded": True,
            "policy_selection_authorized": False,
            "future_profitability_used": False,
        },
        "metrics": {
            "residual_structure_count": int(counts[0]),
            "unique_structure_id_count": int(counts[1]),
            "structures_with_any_prior_common_date_within_15_days": int(counts[2] or 0),
            "structures_without_prior_common_date_within_15_days": int(counts[3] or 0),
            "policy_count": len(grid),
            "reference_policy_id": reference["policy_id"],
            "reference_max_prior_calendar_days": int(reference["max_prior_calendar_days"]),
            "reference_max_holding_shortfall_fraction": float(
                reference["max_holding_shortfall_fraction"]
            ),
            "reference_recoverable_structure_count": int(
                reference["recoverable_structure_count"]
            ),
            "reference_residual_recovery_fraction": float(
                reference["residual_recovery_fraction"]
            ),
            "reference_projected_same_expiration_completion_fraction": float(
                reference["projected_same_expiration_completion_fraction"]
            ),
            "reference_median_prior_calendar_days": reference[
                "median_prior_calendar_days"
            ],
            "reference_p90_prior_calendar_days": reference["p90_prior_calendar_days"],
            "reference_median_holding_shortfall_fraction": reference[
                "median_holding_shortfall_fraction"
            ],
            "reference_p90_holding_shortfall_fraction": reference[
                "p90_holding_shortfall_fraction"
            ],
        },
        "assessment": {
            "training_authorized": False,
            "policy_promotion_authorized": False,
            "reference_candidate_interpretation": (
                "The 5-calendar-day and 20%-of-holding-period rule is a review "
                "reference only. It ensures a recovered row retains at least 80% "
                "of its scheduled holding period while preventing a long-horizon "
                "trade from searching arbitrarily far backward."
            ),
        },
        "paths": {
            **{key: str(value) for key, value in paths.items()},
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "review the policy grid and choose a bounded absolute-plus-relative "
            "prior-close contract. Then run an exact control-parity and economic-outcome "
            "preflight for that single prespecified policy before rematerialization."
        ),
        "canonical_mutation_policy": "none",
        "expectancy_trained": False,
        "training_authorized": False,
        "paper_candidate_lock_authorized": False,
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)
    connection.close()

    print("", flush=True)
    print("--- prior-close policy decision grid compact ---", flush=True)
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(f"residual_structure_count: {EXPECTED_RESIDUAL_ROWS:,}", flush=True)
    print(f"policy_count: {len(grid)}", flush=True)
    print(f"reference_policy_id: {reference['policy_id']}", flush=True)
    print(
        f"reference_recoverable_structure_count: "
        f"{int(reference['recoverable_structure_count']):,}",
        flush=True,
    )
    print(
        f"reference_residual_recovery_fraction: "
        f"{float(reference['residual_recovery_fraction']):.6f}",
        flush=True,
    )
    print(
        f"reference_projected_same_expiration_completion_fraction: "
        f"{float(reference['projected_same_expiration_completion_fraction']):.6f}",
        flush=True,
    )
    print("policy_promotion_authorized: False", flush=True)
    print(f"recommended_next_action: {summary['recommended_next_action']}", flush=True)
    return summary
