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
    all_structure_residual_lifecycle_forensic_audit as residual_audit,
)
from signalforge.backtesting import (
    grouped_selected_noncomplete_root_cause_audit as root_cause_audit,
)


SCHEMA_VERSION = (
    "signalforge_grouped_selected_winner_right_censoring_"
    "construction_audit.v1_0_1"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_winner_right_censoring_"
    "construction_audit"
)

EXPECTED_SHADOW_SUMMARY_SHA256 = (
    "79971da01be437710011eb692bbbda6f831b98345b98f9d20cbb3efe99c3dfae"
)
EXPECTED_SHADOW_SOURCE_SHA256 = (
    "60c506b1993994581c45ebda35fd24431200ade289a72e4bb0b3c773d9c7f5f2"
)
EXPECTED_SHADOW_STREAM_SHA256 = (
    "1f83d1d57e952b4c97af8128a507e536a7a5643e1b089120bdcf250093d387f0"
)
EXPECTED_ROOT_CAUSE_SUMMARY_SHA256 = (
    "abba55bcba8219e56e4ea443abc31d87bbe5849a4a5c57b77e0201ab3514065a"
)
EXPECTED_ROOT_CAUSE_SOURCE_SHA256 = (
    "2ba9aba40c267eec7e67cfe3d98e4747a50ae7ce290e839764cb9d90599fed47"
)
EXPECTED_RESIDUAL_SUMMARY_SHA256 = (
    "91b66cf7c2875966dd75168c2f695033003df95a76c72a3af85deaf56d3ce9ea"
)
EXPECTED_RESIDUAL_SOURCE_SHA256 = (
    "3af1cac9e5f82a9f7a5b84414728f400795040d523fd87c9ce52f7629f197860"
)
EXPECTED_QUOTE_SYMBOL_STATS_SHA256 = (
    "c4d0392f88d7ea742ba47abae1379252c96bf39b65d02ef0c31745c4df69aef7"
)
EXPECTED_QUOTES_VALID_SHA256 = (
    "8ba896bd4556d713dfdf8e68d070efb416d4c2912b5941b6278b1dce4b141321"
)

EXPECTED_SELECTED_WINNERS = 7_150
EXPECTED_FINAL_COMPLETE = 5_146
EXPECTED_FINAL_UNRESOLVED = 2_004
EXPECTED_HISTORY_ENDED_SELECTED = 1_544
HISTORY_ENDED_REASON = (
    "held_contract_quote_history_ended_before_target"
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


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _query_dicts(
    connection: Any,
    sql: str,
    parameters: Sequence[Any] | None = None,
) -> list[dict[str, Any]]:
    cursor = (
        connection.execute(sql)
        if parameters is None
        else connection.execute(sql, parameters)
    )
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _relation_columns(connection: Any, relation: str) -> set[str]:
    return {
        clean(row[0])
        for row in connection.execute(
            f"DESCRIBE {quote_identifier(relation)}"
        ).fetchall()
    }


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
        f"No ready pinned {filename} satisfied the right-censoring contract."
    )


def _verify_file(
    path: Path,
    expected_sha256: str,
    label: str,
) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Missing {label}: {path}")
    actual = sha256(path)
    if actual != expected_sha256:
        raise ValueError(
            f"{label} changed.\nExpected: {expected_sha256}\nActual:   {actual}"
        )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    shadow_path, shadow = _latest_ready_summary(
        repo_root,
        "signalforge_grouped_selected_winner_locked_recovery_"
        "shadow_merge_summary.json",
        EXPECTED_SHADOW_SUMMARY_SHA256,
        lambda value: (
            int((value.get("metrics") or {}).get("selected_winner_count") or 0)
            == EXPECTED_SELECTED_WINNERS
            and int(
                (value.get("metrics") or {}).get(
                    "complete_selected_winner_count"
                )
                or 0
            )
            == EXPECTED_FINAL_COMPLETE
            and int(
                (value.get("metrics") or {}).get(
                    "remaining_noncomplete_count"
                )
                or 0
            )
            == EXPECTED_FINAL_UNRESOLVED
        ),
    )
    root_path, root = _latest_ready_summary(
        repo_root,
        "signalforge_grouped_selected_noncomplete_root_cause_"
        "audit_summary.json",
        EXPECTED_ROOT_CAUSE_SUMMARY_SHA256,
        lambda value: (
            int((value.get("metrics") or {}).get("selected_winner_count") or 0)
            == EXPECTED_SELECTED_WINNERS
            and int(
                (value.get("metrics") or {}).get(
                    "selected_noncomplete_count"
                )
                or 0
            )
            == 2_198
        ),
    )
    residual_path, residual = _latest_ready_summary(
        repo_root,
        "signalforge_all_structure_residual_lifecycle_forensic_"
        "audit_summary.json",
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

    shadow_source = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_winner_locked_recovery_shadow_merge.py"
    )
    root_source = Path(root_cause_audit.__file__).resolve()
    residual_source = Path(residual_audit.__file__).resolve()
    _verify_file(
        shadow_source,
        EXPECTED_SHADOW_SOURCE_SHA256,
        "passing shadow-merge source",
    )
    _verify_file(
        root_source,
        EXPECTED_ROOT_CAUSE_SOURCE_SHA256,
        "passing root-cause source",
    )
    _verify_file(
        residual_source,
        EXPECTED_RESIDUAL_SOURCE_SHA256,
        "passing residual-forensic source",
    )

    shadow_stream = Path(
        clean((shadow.get("cache") or {}).get("shadow_stream_path"))
    )
    _verify_file(
        shadow_stream,
        EXPECTED_SHADOW_STREAM_SHA256,
        "passing shadow selected-winner stream",
    )

    residual_cache = residual.get("cache") or {}
    quote_stats_contract = residual_cache.get("quote_symbol_stats") or {}
    quote_stats_path = Path(clean(quote_stats_contract.get("path")))
    _verify_file(
        quote_stats_path,
        EXPECTED_QUOTE_SYMBOL_STATS_SHA256,
        "quote-symbol history summary",
    )

    residual_inputs = residual.get("inputs") or {}
    quotes_valid_path = Path(
        clean(residual_inputs.get("quotes_valid_path"))
    )
    _verify_file(
        quotes_valid_path,
        EXPECTED_QUOTES_VALID_SHA256,
        "validated quote cache",
    )

    validated_contract = residual_audit.validate_input_contract(
        repo_root
    )
    if (
        clean(validated_contract.get("quotes_valid_sha256"))
        != EXPECTED_QUOTES_VALID_SHA256
    ):
        raise ValueError(
            "Residual audit input contract points to a different quote cache."
        )

    root_inputs = root_cause_audit.discover_inputs(repo_root)
    return {
        "shadow_summary_path": shadow_path,
        "shadow_summary": shadow,
        "shadow_source_path": shadow_source,
        "shadow_stream_path": shadow_stream,
        "root_summary_path": root_path,
        "root_summary": root,
        "root_source_path": root_source,
        "residual_summary_path": residual_path,
        "residual_summary": residual,
        "residual_source_path": residual_source,
        "quote_symbol_stats_path": quote_stats_path,
        "quotes_valid_path": quotes_valid_path,
        "structure_cache_root": Path(
            clean(validated_contract.get("structure_cache_root"))
        ),
        "outcome_parquet_glob":
            clean(validated_contract.get("outcome_parquet_glob")),
        "residual_classification_parquet_glob":
            clean(
                (
                    root_inputs.get(
                        "residual_classification_parquet_glob"
                    )
                    or ""
                )
            ),
    }


def classify_history_ended_structure(
    *,
    target_after_expiration: bool,
    target_not_after_decision: bool,
    leg_count_mismatch: bool,
    missing_contract_identity_count: int,
    history_ended_leg_count: int,
    target_after_global_end: bool,
    missing_leg_without_layer_lineage_count: int,
    missing_leg_source_continued_count: int,
    missing_leg_source_ended_count: int,
) -> str:
    if target_after_expiration:
        return "construction_inconsistency_target_after_expiration"
    if target_not_after_decision:
        return "construction_inconsistency_nonfuture_target"
    if leg_count_mismatch:
        return "construction_inconsistency_leg_count"
    if missing_contract_identity_count:
        return "construction_inconsistency_missing_contract_identity"
    if history_ended_leg_count <= 0:
        return "residual_reason_inconsistency_no_history_ended_leg"
    if target_after_global_end:
        return "global_dataset_right_censored"
    if missing_leg_without_layer_lineage_count:
        return "contract_layer_lineage_missing"
    if (
        missing_leg_source_continued_count > 0
        and missing_leg_source_ended_count > 0
    ):
        return "mixed_source_end_and_contract_truncation"
    if missing_leg_source_continued_count > 0:
        return "contract_history_truncated_while_source_continued"
    if missing_leg_source_ended_count == history_ended_leg_count:
        return "source_layer_right_censored"
    return "unclassified_history_end"



def _average_present(
    rows: Sequence[Mapping[str, Any]],
    column: str,
) -> float | None:
    values = [
        float(row[column])
        for row in rows
        if row.get(column) is not None
    ]
    return sum(values) / len(values) if values else None


def _aggregate_strategy_horizon_rows(
    structure_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, int], list[Mapping[str, Any]]] = {}
    for row in structure_rows:
        key = (
            clean(row.get("strategy")),
            int(row.get("holding_period_days") or 0),
        )
        groups.setdefault(key, []).append(row)

    inside_range_classes = {
        "source_layer_right_censored",
        "contract_history_truncated_while_source_continued",
        "mixed_source_end_and_contract_truncation",
        "contract_layer_lineage_missing",
    }
    result = []
    for (strategy, holding_period_days), rows in groups.items():
        result.append(
            {
                "strategy": strategy,
                "holding_period_days": holding_period_days,
                "structure_count": len(rows),
                "global_dataset_right_censored_count": sum(
                    clean(row.get("right_censoring_class"))
                    == "global_dataset_right_censored"
                    for row in rows
                ),
                "inside_global_range_history_failure_count": sum(
                    clean(row.get("right_censoring_class"))
                    in inside_range_classes
                    for row in rows
                ),
                "average_scheduled_follow_up_days":
                    _average_present(
                        rows,
                        "scheduled_follow_up_days",
                    ),
                "average_global_quote_days_remaining_at_decision":
                    _average_present(
                        rows,
                        "global_quote_days_remaining_at_decision",
                    ),
                "average_maximum_contract_history_shortfall_days":
                    _average_present(
                        rows,
                        "maximum_contract_history_shortfall_days",
                    ),
            }
        )
    return sorted(
        result,
        key=lambda row: (
            -int(row["structure_count"]),
            clean(row["strategy"]),
            int(row["holding_period_days"]),
        ),
    )


def _aggregate_year_rows(
    structure_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[int, list[Mapping[str, Any]]] = {}
    for row in structure_rows:
        key = int(row.get("decision_year") or 0)
        groups.setdefault(key, []).append(row)

    result = []
    for decision_year, rows in groups.items():
        decision_dates = [
            row["decision_date"]
            for row in rows
            if row.get("decision_date") is not None
        ]
        target_dates = [
            row["target_exit_date"]
            for row in rows
            if row.get("target_exit_date") is not None
        ]
        global_count = sum(
            clean(row.get("right_censoring_class"))
            == "global_dataset_right_censored"
            for row in rows
        )
        result.append(
            {
                "decision_year": decision_year,
                "structure_count": len(rows),
                "global_dataset_right_censored_count": global_count,
                "inside_global_range_count": len(rows) - global_count,
                "minimum_decision_date":
                    min(decision_dates) if decision_dates else None,
                "maximum_decision_date":
                    max(decision_dates) if decision_dates else None,
                "minimum_target_exit_date":
                    min(target_dates) if target_dates else None,
                "maximum_target_exit_date":
                    max(target_dates) if target_dates else None,
            }
        )
    return sorted(result, key=lambda row: int(row["decision_year"]))


def _render_report(
    summary: Mapping[str, Any],
    class_rows: Sequence[Mapping[str, Any]],
    strategy_rows: Sequence[Mapping[str, Any]],
) -> str:
    metrics = summary["metrics"]
    assessment = summary["assessment"]
    lines = [
        "# SignalForge right-censoring and construction audit",
        "",
        "## Question answered",
        "",
        (
            "Why were structures constructed when their planned exit could "
            "not later be quote-confirmed?"
        ),
        "",
        "Construction and outcome evaluation are separate operations. A "
        "structure may be valid using information available on its decision "
        "date while its future target remains unobservable at the historical "
        "dataset boundary or loses contract-level quote coverage later.",
        "",
        "## Scope",
        "",
        f"- Selected rank-one decisions: {metrics['selected_winner_count']:,}",
        (
            f"- Remaining history-ended structures audited: "
            f"{metrics['history_ended_structure_count']:,}"
        ),
        (
            f"- Global validated quote range: "
            f"{metrics['global_quote_min_date']} through "
            f"{metrics['global_quote_max_date']}"
        ),
        "",
        "## Classification",
        "",
    ]
    for row in class_rows:
        lines.append(
            f"- {row['right_censoring_class']}: "
            f"{int(row['structure_count']):,}"
        )

    lines.extend(
        [
            "",
            "## Construction validity",
            "",
            (
                f"- Structurally valid at decision under the existing "
                f"rule-compliant universe: "
                f"{metrics['structurally_valid_at_decision_count']:,}"
            ),
            (
                f"- Construction inconsistencies: "
                f"{metrics['construction_inconsistency_count']:,}"
            ),
            (
                f"- Globally right-censored targets: "
                f"{metrics['global_dataset_right_censored_count']:,}"
            ),
            (
                f"- Targets inside the global quote range but missing "
                f"contract/source coverage: "
                f"{metrics['inside_global_range_history_failure_count']:,}"
            ),
            "",
            "## Interpretation",
            "",
            (
                f"- {assessment['construction_interpretation']}"
            ),
            (
                f"- {assessment['evaluation_interpretation']}"
            ),
            (
                "- A target date is a lifecycle instruction. It is not proof "
                "that executable quotes exist on that future date."
            ),
            (
                "- Candidate generation must not inspect future realized "
                "quotes. The backtest evaluator, however, must mark decisions "
                "without a complete follow-up window as censored rather than "
                "treating them as observed trades."
            ),
            "",
            "## Largest strategy/horizon groups",
            "",
        ]
    )
    for row in strategy_rows[:12]:
        lines.append(
            f"- {row['strategy']} / {row['holding_period_days']} days: "
            f"{int(row['structure_count']):,}; "
            f"global right-censored "
            f"{int(row['global_dataset_right_censored_count']):,}; "
            f"contract/source failures "
            f"{int(row['inside_global_range_history_failure_count']):,}"
        )

    lines.extend(
        [
            "",
            "## Authorization",
            "",
            "- Outcome rows changed: **No**",
            "- Recovery policy changed: **No**",
            "- Portfolio replay performed: **No**",
            "- Expectancy trained: **No**",
            "- Canonical artifacts mutated: **No**",
            "- Promotion or commit performed: **No**",
            "",
        ]
    )
    return "\n".join(lines)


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
                "shadow_summary_sha256":
                    sha256(inputs["shadow_summary_path"]),
                "root_summary_sha256":
                    sha256(inputs["root_summary_path"]),
                "residual_summary_sha256":
                    sha256(inputs["residual_summary_path"]),
                "quote_stats_sha256":
                    sha256(inputs["quote_symbol_stats_path"]),
                "quotes_valid_sha256":
                    sha256(inputs["quotes_valid_path"]),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:24]
    cache_root = (
        repo_root
        / "artifacts"
        / "grouped_selected_winner_right_censoring_"
        "construction_audit_cache"
        / cache_key
    )
    cache_root.mkdir(parents=True, exist_ok=True)

    connection = residual_audit._open_connection(
        structure_cache=inputs["structure_cache_root"],
        quotes_path=inputs["quotes_valid_path"],
        outcome_glob=inputs["outcome_parquet_glob"],
        temp_directory=cache_root / "duckdb_tmp",
        threads=threads,
        memory_limit=memory_limit,
    )
    connection.execute(
        f"""
        CREATE VIEW residual_classifications AS
        SELECT *
          FROM read_parquet(
               {sql_literal(
                   inputs[
                       "residual_classification_parquet_glob"
                   ]
               )},
               hive_partitioning=true
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW shadow_stream AS
        SELECT *
          FROM read_parquet(
               {sql_literal(inputs["shadow_stream_path"].as_posix())}
          )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW quote_symbol_stats AS
        SELECT *
          FROM read_parquet(
               {sql_literal(
                   inputs["quote_symbol_stats_path"].as_posix()
               )}
          )
        """
    )

    global_quote_row = connection.execute(
        """
        SELECT MIN(quote_date),
               MAX(quote_date),
               COUNT(DISTINCT quote_date)::BIGINT,
               COUNT(DISTINCT layer_id)::BIGINT,
               COUNT(DISTINCT option_symbol_norm)::BIGINT
          FROM quotes_valid
        """
    ).fetchone()
    global_quote_min_date = global_quote_row[0]
    global_quote_max_date = global_quote_row[1]
    if global_quote_max_date is None:
        raise ValueError("Validated quote cache contains no quote dates.")

    connection.execute(
        """
        CREATE TEMP TABLE layer_global_stats AS
        SELECT layer_id,
               MIN(layer_type) AS layer_type,
               MIN(quote_date) AS layer_min_quote_date,
               MAX(quote_date) AS layer_max_quote_date,
               COUNT(*)::BIGINT AS valid_quote_row_count,
               COUNT(DISTINCT quote_date)::BIGINT
                   AS valid_quote_date_count,
               COUNT(DISTINCT option_symbol_norm)::BIGINT
                   AS option_symbol_count
          FROM quotes_valid
         GROUP BY layer_id
        """
    )

    connection.execute(
        f"""
        CREATE TEMP TABLE history_ended_structures AS
        SELECT sh.structure_id,
               r.source_strategy_candidate_id,
               r.decision_date,
               CAST(r.decision_year AS INTEGER) AS decision_year,
               r.symbol,
               r.strategy,
               r.holding_period_days,
               sh.outcome_geometry_class,
               sh.expectancy_status,
               sh.expectancy_basis_level,
               sh.historical_positive_outcome_probability,
               sh.historical_expected_adjusted_return,
               r.lifecycle_policy_id,
               r.is_current_control,
               r.target_exit_date,
               r.original_end_date,
               r.extension_end_date,
               r.earliest_expiration,
               r.selected_leg_count,
               r.observed_leg_count,
               r.history_ended_before_target_leg_count,
               r.earliest_leg_history_date,
               r.latest_leg_history_date,
               r.entry_calendar_dte,
               r.target_to_expiration_days,
               r.entry_max_relative_spread,
               r.entry_zero_bid_leg_count,
               r.entry_min_open_interest,
               r.entry_min_volume,
               r.entry_min_leg_dte,
               sh.data_state,
               sh.shadow_outcome_source
          FROM shadow_stream sh
          JOIN residual_classifications r USING (structure_id)
         WHERE sh.data_state<>'complete'
           AND r.primary_reason={sql_literal(HISTORY_ENDED_REASON)}
        """
    )
    history_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM history_ended_structures"
        ).fetchone()[0]
    )
    if history_count != EXPECTED_HISTORY_ENDED_SELECTED:
        raise ValueError(
            "History-ended selected count changed: "
            f"expected {EXPECTED_HISTORY_ENDED_SELECTED}, "
            f"found {history_count}."
        )

    leg_columns = _relation_columns(connection, "legs_all")
    bid_expression = (
        "TRY_CAST(l.bid AS DOUBLE)"
        if "bid" in leg_columns
        else "NULL::DOUBLE"
    )
    ask_expression = (
        "TRY_CAST(l.ask AS DOUBLE)"
        if "ask" in leg_columns
        else "NULL::DOUBLE"
    )
    mid_column = (
        "mid_price" if "mid_price" in leg_columns
        else "mid" if "mid" in leg_columns
        else None
    )
    mid_expression = (
        f"TRY_CAST(l.{quote_identifier(mid_column)} AS DOUBLE)"
        if mid_column
        else "NULL::DOUBLE"
    )
    option_symbol_column = (
        "option_symbol"
        if "option_symbol" in leg_columns
        else "contract_symbol"
        if "contract_symbol" in leg_columns
        else None
    )
    if option_symbol_column is None:
        raise ValueError(
            "Structure legs omit option_symbol/contract_symbol."
        )

    connection.execute(
        f"""
        CREATE TEMP TABLE target_legs AS
        SELECT h.structure_id,
               h.decision_date,
               h.decision_year,
               h.symbol,
               h.strategy,
               h.holding_period_days,
               h.target_exit_date,
               h.earliest_expiration,
               h.selected_leg_count,
               l.leg_index,
               upper(
                   replace(
                       COALESCE(
                           CAST(
                               l.{quote_identifier(option_symbol_column)}
                               AS VARCHAR
                           ),
                           ''
                       ),
                       ' ',
                       ''
                   )
               ) AS option_symbol_norm,
               {bid_expression} AS entry_bid,
               {ask_expression} AS entry_ask,
               {mid_expression} AS entry_mid
          FROM history_ended_structures h
          JOIN legs_all l USING (structure_id)
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE target_option_symbols AS
        SELECT DISTINCT option_symbol_norm
          FROM target_legs
         WHERE option_symbol_norm<>''
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE target_contract_layer_stats AS
        SELECT q.option_symbol_norm,
               q.layer_id,
               MIN(q.layer_type) AS layer_type,
               MIN(q.quote_date) AS contract_layer_min_quote_date,
               MAX(q.quote_date) AS contract_layer_max_quote_date,
               COUNT(*)::BIGINT AS contract_layer_quote_row_count,
               COUNT(DISTINCT q.quote_date)::BIGINT
                   AS contract_layer_quote_date_count
          FROM quotes_valid q
          JOIN target_option_symbols t USING (option_symbol_norm)
         GROUP BY q.option_symbol_norm,q.layer_id
        """
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE target_leg_scope AS
        SELECT tl.structure_id,
               tl.leg_index,
               tl.decision_date,
               tl.decision_year,
               tl.symbol,
               tl.strategy,
               tl.holding_period_days,
               tl.target_exit_date,
               tl.earliest_expiration,
               tl.selected_leg_count,
               tl.option_symbol_norm,
               tl.entry_bid,
               tl.entry_ask,
               tl.entry_mid,
               qs.first_valid_quote_date,
               qs.last_valid_quote_date,
               COALESCE(qs.valid_quote_row_count,0)::BIGINT
                   AS all_history_valid_quote_row_count,
               COALESCE(qs.valid_quote_date_count,0)::BIGINT
                   AS all_history_valid_quote_date_count,
               COALESCE(qs.valid_layer_count,0)::BIGINT
                   AS all_history_valid_layer_count,
               CASE
                 WHEN tl.option_symbol_norm='' THEN 1 ELSE 0
               END AS missing_contract_identity_flag,
               CASE
                 WHEN tl.entry_bid IS NOT NULL
                       OR tl.entry_ask IS NOT NULL
                       OR tl.entry_mid IS NOT NULL
                   THEN 1 ELSE 0
               END AS entry_price_evidence_flag,
               CASE
                 WHEN qs.last_valid_quote_date<tl.target_exit_date
                   THEN 1 ELSE 0
               END AS contract_history_ended_before_target_flag,
               COUNT(DISTINCT cls.layer_id)::BIGINT
                   AS contract_layer_count,
               COUNT(
                   DISTINCT CASE
                     WHEN lgs.layer_max_quote_date>=tl.target_exit_date
                       THEN cls.layer_id
                   END
               )::BIGINT AS source_layers_continuing_through_target_count,
               COUNT(
                   DISTINCT CASE
                     WHEN cls.contract_layer_max_quote_date
                              <tl.target_exit_date
                      AND lgs.layer_max_quote_date>=tl.target_exit_date
                       THEN cls.layer_id
                   END
               )::BIGINT
                   AS contract_layers_ended_while_source_continued_count,
               COUNT(
                   DISTINCT CASE
                     WHEN cls.contract_layer_max_quote_date
                              <tl.target_exit_date
                      AND lgs.layer_max_quote_date<tl.target_exit_date
                       THEN cls.layer_id
                   END
               )::BIGINT
                   AS contract_and_source_layers_ended_count,
               MAX(
                   CASE
                     WHEN cls.contract_layer_max_quote_date
                              <tl.target_exit_date
                      AND lgs.layer_max_quote_date>=tl.target_exit_date
                       THEN lgs.layer_max_quote_date
                   END
               ) AS continuing_source_max_quote_date,
               DATE_DIFF(
                   'day',
                   qs.last_valid_quote_date,
                   tl.target_exit_date
               ) AS contract_history_shortfall_days,
               CASE
                 WHEN tl.target_exit_date>{sql_literal(global_quote_max_date)}
                   THEN DATE_DIFF(
                       'day',
                       {sql_literal(global_quote_max_date)},
                       tl.target_exit_date
                   )
                 ELSE 0
               END AS target_days_beyond_global_quote_end
          FROM target_legs tl
          LEFT JOIN quote_symbol_stats qs USING (option_symbol_norm)
          LEFT JOIN target_contract_layer_stats cls
            USING (option_symbol_norm)
          LEFT JOIN layer_global_stats lgs USING (layer_id)
         GROUP BY ALL
        """
    )

    structure_rows = _query_dicts(
        connection,
        f"""
        SELECT h.*,
               COUNT(ls.leg_index)::INTEGER AS audited_leg_count,
               SUM(ls.missing_contract_identity_flag)::INTEGER
                   AS missing_contract_identity_count,
               SUM(
                   CASE WHEN ls.entry_price_evidence_flag=0
                        THEN 1 ELSE 0 END
               )::INTEGER AS legs_without_entry_price_evidence_count,
               SUM(
                   ls.contract_history_ended_before_target_flag
               )::INTEGER AS audited_history_ended_leg_count,
               SUM(
                   CASE
                     WHEN ls.contract_history_ended_before_target_flag=1
                      AND ls.contract_layer_count=0
                       THEN 1 ELSE 0
                   END
               )::INTEGER
                   AS missing_leg_without_layer_lineage_count,
               SUM(
                   CASE
                     WHEN ls.contract_history_ended_before_target_flag=1
                      AND ls.source_layers_continuing_through_target_count>0
                       THEN 1 ELSE 0
                   END
               )::INTEGER AS missing_leg_source_continued_count,
               SUM(
                   CASE
                     WHEN ls.contract_history_ended_before_target_flag=1
                      AND ls.source_layers_continuing_through_target_count=0
                      AND ls.contract_layer_count>0
                       THEN 1 ELSE 0
                   END
               )::INTEGER AS missing_leg_source_ended_count,
               MIN(ls.first_valid_quote_date)
                   AS earliest_contract_quote_date,
               MAX(ls.last_valid_quote_date)
                   AS latest_contract_quote_date,
               MAX(ls.contract_history_shortfall_days)
                   AS maximum_contract_history_shortfall_days,
               MAX(ls.target_days_beyond_global_quote_end)
                   AS target_days_beyond_global_quote_end,
               DATE_DIFF(
                   'day',
                   h.decision_date,
                   h.target_exit_date
               ) AS scheduled_follow_up_days,
               DATE_DIFF(
                   'day',
                   h.decision_date,
                   {sql_literal(global_quote_max_date)}
               ) AS global_quote_days_remaining_at_decision,
               CASE
                 WHEN h.target_exit_date>{sql_literal(global_quote_max_date)}
                   THEN 1 ELSE 0
               END AS target_after_global_quote_end_flag,
               CASE
                 WHEN h.target_exit_date>h.earliest_expiration
                   THEN 1 ELSE 0
               END AS target_after_expiration_flag,
               CASE
                 WHEN h.target_exit_date<=h.decision_date
                   THEN 1 ELSE 0
               END AS target_not_after_decision_flag
          FROM history_ended_structures h
          JOIN target_leg_scope ls USING (structure_id)
         GROUP BY ALL
         ORDER BY h.structure_id
        """,
    )

    for row in structure_rows:
        row["leg_count_mismatch_flag"] = (
            int(row.get("audited_leg_count") or 0)
            != int(row.get("selected_leg_count") or 0)
            or int(row.get("observed_leg_count") or 0)
            != int(row.get("selected_leg_count") or 0)
        )
        row["right_censoring_class"] = (
            classify_history_ended_structure(
                target_after_expiration=bool(
                    row.get("target_after_expiration_flag")
                ),
                target_not_after_decision=bool(
                    row.get("target_not_after_decision_flag")
                ),
                leg_count_mismatch=bool(
                    row["leg_count_mismatch_flag"]
                ),
                missing_contract_identity_count=int(
                    row.get("missing_contract_identity_count") or 0
                ),
                history_ended_leg_count=int(
                    row.get("audited_history_ended_leg_count") or 0
                ),
                target_after_global_end=bool(
                    row.get("target_after_global_quote_end_flag")
                ),
                missing_leg_without_layer_lineage_count=int(
                    row.get(
                        "missing_leg_without_layer_lineage_count"
                    )
                    or 0
                ),
                missing_leg_source_continued_count=int(
                    row.get("missing_leg_source_continued_count") or 0
                ),
                missing_leg_source_ended_count=int(
                    row.get("missing_leg_source_ended_count") or 0
                ),
            )
        )
        row["structurally_valid_at_decision_flag"] = (
            not bool(row.get("target_after_expiration_flag"))
            and not bool(row.get("target_not_after_decision_flag"))
            and not bool(row["leg_count_mismatch_flag"])
            and int(row.get("missing_contract_identity_count") or 0) == 0
        )
        row["globally_evaluable_at_dataset_cutoff_flag"] = (
            not bool(row.get("target_after_global_quote_end_flag"))
        )
        row["construction_evaluation_state"] = (
            "construction_inconsistency"
            if not row["structurally_valid_at_decision_flag"]
            else (
                "valid_construction_but_globally_right_censored"
                if bool(row.get("target_after_global_quote_end_flag"))
                else (
                    "valid_construction_globally_evaluable_but_"
                    "contract_or_source_history_missing"
                )
            )
        )

    class_counts: dict[str, int] = {}
    for row in structure_rows:
        label = clean(row["right_censoring_class"])
        class_counts[label] = class_counts.get(label, 0) + 1
    class_rows = [
        {
            "right_censoring_class": label,
            "structure_count": count,
            "structure_fraction": count / history_count,
        }
        for label, count in sorted(
            class_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]

    strategy_rows = _aggregate_strategy_horizon_rows(
        structure_rows
    )
    year_rows = _aggregate_year_rows(structure_rows)
    layer_rows = _query_dicts(
        connection,
        """
        SELECT *
          FROM layer_global_stats
         ORDER BY layer_max_quote_date DESC,layer_id
        """,
    )
    leg_rows = _query_dicts(
        connection,
        """
        SELECT *
          FROM target_leg_scope
         ORDER BY structure_id,leg_index
        """,
    )

    connection.execute(
        f"""
        CREATE TEMP VIEW selected_lifecycle AS
        SELECT sh.structure_id,
               o.decision_date,
               CAST(o.decision_year AS INTEGER) AS decision_year,
               o.symbol,
               o.strategy,
               o.holding_period_days,
               o.target_exit_date,
               o.earliest_expiration,
               sh.data_state,
               sh.shadow_outcome_source
          FROM shadow_stream sh
          JOIN outcomes_all o USING (structure_id)
        """
    )
    cutoff_rows = _query_dicts(
        connection,
        f"""
        SELECT strategy,
               holding_period_days,
               COUNT(*)::BIGINT AS selected_count,
               SUM(
                   CASE WHEN target_exit_date
                                  <={sql_literal(global_quote_max_date)}
                        THEN 1 ELSE 0 END
               )::BIGINT AS globally_evaluable_count,
               SUM(
                   CASE WHEN target_exit_date
                                   >{sql_literal(global_quote_max_date)}
                        THEN 1 ELSE 0 END
               )::BIGINT AS globally_right_censored_count,
               SUM(
                   CASE WHEN target_exit_date
                                   >{sql_literal(global_quote_max_date)}
                         AND data_state='complete'
                        THEN 1 ELSE 0 END
               )::BIGINT AS impossible_complete_after_global_end_count,
               MAX(
                   CASE WHEN target_exit_date
                                  <={sql_literal(global_quote_max_date)}
                        THEN decision_date END
               ) AS latest_globally_evaluable_decision_date,
               MIN(
                   CASE WHEN target_exit_date
                                   >{sql_literal(global_quote_max_date)}
                        THEN decision_date END
               ) AS earliest_globally_censored_decision_date
          FROM selected_lifecycle
         GROUP BY 1,2
         ORDER BY selected_count DESC,strategy,holding_period_days
        """,
    )
    selected_global_counts = connection.execute(
        f"""
        SELECT COUNT(*)::BIGINT,
               SUM(
                   CASE WHEN target_exit_date
                                  <={sql_literal(global_quote_max_date)}
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN target_exit_date
                                   >{sql_literal(global_quote_max_date)}
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN target_exit_date>earliest_expiration
                        THEN 1 ELSE 0 END
               )::BIGINT,
               SUM(
                   CASE WHEN target_exit_date<=decision_date
                        THEN 1 ELSE 0 END
               )::BIGINT
          FROM selected_lifecycle
        """
    ).fetchone()

    construction_inconsistency_count = sum(
        1
        for row in structure_rows
        if not bool(row["structurally_valid_at_decision_flag"])
    )
    globally_right_censored_count = class_counts.get(
        "global_dataset_right_censored",
        0,
    )
    inside_global_range_failure_count = (
        history_count
        - globally_right_censored_count
        - construction_inconsistency_count
    )
    unclassified_count = sum(
        count
        for label, count in class_counts.items()
        if label.startswith("unclassified")
        or label.startswith("residual_reason_inconsistency")
    )
    lineage_missing_count = class_counts.get(
        "contract_layer_lineage_missing",
        0,
    )

    checks = {
        "shadow_summary_exact":
            sha256(inputs["shadow_summary_path"])
            == EXPECTED_SHADOW_SUMMARY_SHA256,
        "shadow_source_exact":
            sha256(inputs["shadow_source_path"])
            == EXPECTED_SHADOW_SOURCE_SHA256,
        "shadow_stream_exact":
            sha256(inputs["shadow_stream_path"])
            == EXPECTED_SHADOW_STREAM_SHA256,
        "root_cause_summary_exact":
            sha256(inputs["root_summary_path"])
            == EXPECTED_ROOT_CAUSE_SUMMARY_SHA256,
        "root_cause_source_exact":
            sha256(inputs["root_source_path"])
            == EXPECTED_ROOT_CAUSE_SOURCE_SHA256,
        "residual_summary_exact":
            sha256(inputs["residual_summary_path"])
            == EXPECTED_RESIDUAL_SUMMARY_SHA256,
        "residual_source_exact":
            sha256(inputs["residual_source_path"])
            == EXPECTED_RESIDUAL_SOURCE_SHA256,
        "quote_symbol_stats_exact":
            sha256(inputs["quote_symbol_stats_path"])
            == EXPECTED_QUOTE_SYMBOL_STATS_SHA256,
        "quotes_valid_exact":
            sha256(inputs["quotes_valid_path"])
            == EXPECTED_QUOTES_VALID_SHA256,
        "selected_lifecycle_rows_exact":
            int(selected_global_counts[0] or 0)
            == EXPECTED_SELECTED_WINNERS,
        "history_ended_selected_count_exact":
            history_count == EXPECTED_HISTORY_ENDED_SELECTED,
        "history_ended_structures_unique":
            len(
                {
                    clean(row["structure_id"])
                    for row in structure_rows
                }
            )
            == EXPECTED_HISTORY_ENDED_SELECTED,
        "history_ended_classification_exhaustive":
            sum(class_counts.values())
            == EXPECTED_HISTORY_ENDED_SELECTED,
        "history_ended_classification_known":
            unclassified_count == 0,
        "contract_layer_lineage_complete":
            lineage_missing_count == 0,
        "selected_target_after_expiration_zero":
            int(selected_global_counts[3] or 0) == 0,
        "selected_nonfuture_target_zero":
            int(selected_global_counts[4] or 0) == 0,
        "complete_outcome_after_global_quote_end_zero":
            all(
                int(
                    row.get(
                        "impossible_complete_after_global_end_count"
                    )
                    or 0
                )
                == 0
                for row in cutoff_rows
            ),
        "construction_evaluation_split_created":
            len(class_rows) > 0
            and len(strategy_rows) > 0
            and len(year_rows) > 0,
        "outcomes_not_recomputed": True,
        "outcome_stream_not_mutated": True,
        "recovery_policy_not_changed": True,
        "portfolio_replay_not_performed": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
        "commit_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    sample_rows = sorted(
        structure_rows,
        key=lambda row: (
            clean(row["right_censoring_class"]),
            -int(row.get("maximum_contract_history_shortfall_days") or 0),
            clean(row["structure_id"]),
        ),
    )[:300]

    paths = {
        "structure_classification":
            output_dir
            / "signalforge_history_ended_selected_structure_classification.csv",
        "leg_quote_scope":
            output_dir
            / "signalforge_history_ended_selected_leg_quote_scope.csv",
        "class_counts":
            output_dir
            / "signalforge_history_ended_selected_class_counts.csv",
        "by_strategy_horizon":
            output_dir
            / "signalforge_history_ended_selected_by_strategy_horizon.csv",
        "by_year":
            output_dir
            / "signalforge_history_ended_selected_by_year.csv",
        "layer_date_ranges":
            output_dir
            / "signalforge_valid_quote_layer_date_ranges.csv",
        "selected_evaluation_cutoff":
            output_dir
            / "signalforge_selected_winner_global_evaluation_cutoff.csv",
        "samples":
            output_dir
            / "signalforge_history_ended_selected_classification_samples.csv",
        "report":
            output_dir
            / "signalforge_selected_winner_right_censoring_"
            "construction_audit_report.md",
    }
    write_csv(paths["structure_classification"], structure_rows)
    write_csv(paths["leg_quote_scope"], leg_rows)
    write_csv(paths["class_counts"], class_rows)
    write_csv(paths["by_strategy_horizon"], strategy_rows)
    write_csv(paths["by_year"], year_rows)
    write_csv(paths["layer_date_ranges"], layer_rows)
    write_csv(paths["selected_evaluation_cutoff"], cutoff_rows)
    write_csv(paths["samples"], sample_rows)

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_winner_right_censoring_"
        "construction_audit_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_winner_right_censoring_"
            "construction_audit_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "inputs": {
            "shadow_summary_path": str(inputs["shadow_summary_path"]),
            "shadow_summary_sha256":
                sha256(inputs["shadow_summary_path"]),
            "shadow_source_path": str(inputs["shadow_source_path"]),
            "shadow_source_sha256":
                sha256(inputs["shadow_source_path"]),
            "shadow_stream_path": str(inputs["shadow_stream_path"]),
            "shadow_stream_sha256":
                sha256(inputs["shadow_stream_path"]),
            "root_cause_summary_path":
                str(inputs["root_summary_path"]),
            "root_cause_summary_sha256":
                sha256(inputs["root_summary_path"]),
            "root_cause_source_path":
                str(inputs["root_source_path"]),
            "root_cause_source_sha256":
                sha256(inputs["root_source_path"]),
            "residual_summary_path":
                str(inputs["residual_summary_path"]),
            "residual_summary_sha256":
                sha256(inputs["residual_summary_path"]),
            "residual_source_path":
                str(inputs["residual_source_path"]),
            "residual_source_sha256":
                sha256(inputs["residual_source_path"]),
            "quote_symbol_stats_path":
                str(inputs["quote_symbol_stats_path"]),
            "quote_symbol_stats_sha256":
                sha256(inputs["quote_symbol_stats_path"]),
            "quotes_valid_path": str(inputs["quotes_valid_path"]),
            "quotes_valid_sha256":
                sha256(inputs["quotes_valid_path"]),
        },
        "audit_contract": {
            "construction_and_outcome_evaluation_are_separate":
                True,
            "candidate_generation_may_not_inspect_future_realized_quotes":
                True,
            "target_exit_date_is_a_lifecycle_instruction_not_quote_proof":
                True,
            "global_right_censored_rows_are_not_observed_outcomes":
                True,
            "inside_range_contract_history_failures_are_data_coverage_issues":
                True,
            "right_censored_rows_are_not_losses_or_zero_pnl": True,
        },
        "metrics": {
            "selected_winner_count":
                int(selected_global_counts[0] or 0),
            "globally_evaluable_selected_count":
                int(selected_global_counts[1] or 0),
            "globally_right_censored_selected_count":
                int(selected_global_counts[2] or 0),
            "history_ended_structure_count": history_count,
            "structurally_valid_at_decision_count":
                history_count - construction_inconsistency_count,
            "construction_inconsistency_count":
                construction_inconsistency_count,
            "global_dataset_right_censored_count":
                globally_right_censored_count,
            "inside_global_range_history_failure_count":
                inside_global_range_failure_count,
            "right_censoring_class_counts":
                class_counts,
            "global_quote_min_date": global_quote_min_date,
            "global_quote_max_date": global_quote_max_date,
            "global_quote_date_count":
                int(global_quote_row[2] or 0),
            "global_quote_layer_count":
                int(global_quote_row[3] or 0),
            "global_quote_option_symbol_count":
                int(global_quote_row[4] or 0),
            "history_ended_leg_row_count": len(leg_rows),
            "layer_count": len(layer_rows),
        },
        "assessment": {
            "construction_interpretation": (
                "A structure should have been constructed when it was "
                "rule-compliant and executable using decision-date evidence. "
                "The construction engine must not use future quote survival "
                "as an eligibility filter."
            ),
            "evaluation_interpretation": (
                "The historical evaluator must separately require that the "
                "planned target lies inside the available follow-up window "
                "and that every held contract retains valid quote coverage. "
                "Failures of that evaluation requirement are censored or "
                "data-incomplete observations, not invalid entry decisions."
            ),
            "global_dataset_right_censoring_present":
                globally_right_censored_count > 0,
            "contract_or_source_history_failure_inside_global_range_present":
                inside_global_range_failure_count > 0,
            "construction_rule_defect_detected":
                construction_inconsistency_count > 0,
            "backtest_decision_cutoff_required":
                globally_right_censored_count > 0,
            "contract_data_repair_required":
                inside_global_range_failure_count > 0,
            "outcome_backfill_authorized": False,
            "recovery_policy_change_authorized": False,
            "complete_stream_performance_claim_authorized": False,
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "Use the audit classification to separate global right-censoring "
            "from contract/source quote truncation. Exclude globally "
            "right-censored decisions from the evaluable backtest denominator "
            "using target_exit_date, and pursue source-specific data repair "
            "only for targets that were inside the validated global quote "
            "range."
            if not blockers
            else "resolve audit blockers before changing the backtest denominator or data-repair plan."
        ),
        "outcomes_recomputed": False,
        "outcome_stream_mutated": False,
        "recovery_policy_changed": False,
        "portfolio_replay_performed": False,
        "expectancy_trained": False,
        "training_authorized": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)
    paths["report"].write_text(
        _render_report(
            summary,
            class_rows,
            strategy_rows,
        ),
        encoding="utf-8",
    )

    connection.close()

    print("", flush=True)
    print(
        "--- selected-winner right-censoring construction audit compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(f"blocker_count: {summary['blocker_count']}", flush=True)
    print(
        f"history_ended_structure_count: {history_count:,}",
        flush=True,
    )
    print(
        "global_quote_range: "
        f"{global_quote_min_date} through {global_quote_max_date}",
        flush=True,
    )
    print(
        "global_dataset_right_censored_count: "
        f"{globally_right_censored_count:,}",
        flush=True,
    )
    print(
        "inside_global_range_history_failure_count: "
        f"{inside_global_range_failure_count:,}",
        flush=True,
    )
    print(
        "construction_inconsistency_count: "
        f"{construction_inconsistency_count:,}",
        flush=True,
    )
    print(
        "right_censoring_class_counts: "
        f"{json.dumps(class_counts, sort_keys=True)}",
        flush=True,
    )
    print("outcome_stream_mutated: False", flush=True)
    print("portfolio_replay_performed: False", flush=True)
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
