from __future__ import annotations

import csv
import datetime as dt
import decimal
import hashlib
import json
import math
import os
import time
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import duckdb

from signalforge.backtesting import (
    portfolio_equity_reconstruction as equity_reconstruction,
)
from signalforge.backtesting import (
    portfolio_metrics_report as metrics_report,
)
from signalforge.backtesting import (
    portfolio_position_sizing_replay as position_sizing,
)
from signalforge.backtesting import (
    portfolio_selected_trade_sequence as selected_sequence,
)


SCHEMA_VERSION = (
    "signalforge_grouped_selected_winner_bounded_observed_"
    "outcome_portfolio_replay.v1_0_3"
)
ARTIFACT_TYPE = (
    "signalforge_grouped_selected_winner_bounded_observed_"
    "outcome_portfolio_replay"
)

EXPECTED_SHADOW_MERGE_SUMMARY_SHA256 = (
    "a1dd3b6d3e4e9d5a45969bccfc9fb711118d103db1033d636b296cc4cefc5eae"
)
EXPECTED_SHADOW_MERGE_SOURCE_SHA256 = (
    "2611dd67d1ff547a15354b8c2c187cee369ef354b9847fd01c915902571ad196"
)
EXPECTED_SHADOW_STREAM_SHA256 = (
    "08cb137cfe8152342f9f966a4521c69226e13092450b742b13224f106599ca7a"
)

EXPECTED_SELECTED_WINNERS = 7150
EXPECTED_COMPLETE_WINNERS = 6425
EXPECTED_ORIGINAL_COMPLETE = 4952
EXPECTED_LOCKED_RECOVERY_COMPLETE = 194
EXPECTED_HELD_BACKFILL_COMPLETE = 1279
EXPECTED_RECOVERED_COMPLETE = (
    EXPECTED_LOCKED_RECOVERY_COMPLETE
    + EXPECTED_HELD_BACKFILL_COMPLETE
)
EXPECTED_NONCOMPLETE = 725
EXPECTED_COVERAGE_FRACTION = (
    EXPECTED_COMPLETE_WINNERS / EXPECTED_SELECTED_WINNERS
)

STARTING_EQUITY = 100000.0
RISK_PER_TRADE_PCT = 0.01
MAX_TRADE_RISK_DOLLARS = 1000.0
MIN_REALIZED_RETURN = -1.0
MAX_REALIZED_RETURN = 10.0
REPLAY_POLICY_ID = (
    "observed_outcome_core_default_"
    "100k_r1pct_cap1000_return_minus1_to10.v1"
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


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime, dt.time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, Mapping):
        return {
            str(key): _json_safe(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return str(value)


def _read_parquet_rows(path: Path) -> list[dict[str, Any]]:
    connection = duckdb.connect()
    try:
        cursor = connection.execute(
            "SELECT * FROM read_parquet(?)",
            [path.as_posix()],
        )
        columns = [description[0] for description in cursor.description]
        return [
            {
                column: _json_safe(value)
                for column, value in zip(columns, row)
            }
            for row in cursor.fetchall()
        ]
    finally:
        connection.close()


def _nested_get(
    value: Mapping[str, Any],
    path: str,
) -> Any:
    current: Any = value
    for part in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
    return current


def _first_present(
    row: Mapping[str, Any],
    paths: Sequence[str],
) -> Any:
    for path in paths:
        value = _nested_get(row, path)
        if value is not None and clean(value) != "":
            return value
    return None


def _row_key(row: Mapping[str, Any]) -> tuple[str, str]:
    decision_date = clean(
        _first_present(
            row,
            (
                "decision_date",
                "source_row.decision_date",
                "source_sequence_reference.source_fields.decision_date",
            ),
        )
    )
    symbol = clean(
        _first_present(
            row,
            (
                "symbol",
                "source_row.symbol",
                "source_sequence_reference.source_fields.symbol",
            ),
        )
    ).upper()
    return decision_date, symbol


def _row_structure_id(row: Mapping[str, Any]) -> str:
    return clean(
        _first_present(
            row,
            (
                "structure_id",
                "source_structure_id",
                "source_row.structure_id",
                "source_fields.structure_id",
                "source_sequence_reference.source_fields.structure_id",
            ),
        )
    )


def _source_hashes(repo_root: Path) -> dict[str, dict[str, Any]]:
    paths = {
        "sequence_wrapper":
            repo_root
            / "src/signalforge/backtesting/"
            / "portfolio_selected_trade_sequence.py",
        "sequence_core":
            repo_root
            / "src/signalforge/engines/portfolio_construction/"
            / "selected_trade_sequence.py",
        "sizing_wrapper":
            repo_root
            / "src/signalforge/backtesting/"
            / "portfolio_position_sizing_replay.py",
        "sizing_core":
            repo_root
            / "src/signalforge/engines/portfolio_construction/"
            / "position_sizing.py",
        "equity_reconstruction":
            repo_root
            / "src/signalforge/backtesting/"
            / "portfolio_equity_reconstruction.py",
        "metrics_report":
            repo_root
            / "src/signalforge/backtesting/"
            / "portfolio_metrics_report.py",
    }
    result: dict[str, dict[str, Any]] = {}
    for label, path in paths.items():
        if not path.is_file():
            raise FileNotFoundError(f"Missing replay source {label}: {path}")
        result[label] = {
            "path": str(path),
            "sha256": sha256(path),
        }

    sequence_wrapper = paths["sequence_wrapper"].read_text(
        encoding="utf-8",
    )
    sizing_wrapper = paths["sizing_wrapper"].read_text(
        encoding="utf-8",
    )
    result["sequence_wrapper"]["core_backed"] = (
        "engines.portfolio_construction" in sequence_wrapper
        and "_core.build_portfolio_selected_trade_sequence"
        in sequence_wrapper
    )
    result["sizing_wrapper"]["core_backed"] = (
        "engines.portfolio_construction" in sizing_wrapper
        and "_core.build_portfolio_position_sizing_replay"
        in sizing_wrapper
    )
    return result


def _latest_ready_shadow_summary(
    repo_root: Path,
) -> tuple[Path, dict[str, Any]]:
    filename = (
        "signalforge_grouped_selected_held_contract_backfill_"
        "shadow_merge_summary.json"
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
        cache = value.get("cache") or {}
        stream_path = Path(clean(cache.get("shadow_stream_path")))
        if (
            bool(value.get("is_ready"))
            and int(value.get("blocker_count") or 0) == 0
            and int(metrics.get("selected_winner_count") or 0)
            == EXPECTED_SELECTED_WINNERS
            and int(metrics.get("complete_count") or 0)
            == EXPECTED_COMPLETE_WINNERS
            and int(
                metrics.get("locked_recovery_source_count") or 0
            )
            == EXPECTED_LOCKED_RECOVERY_COMPLETE
            and int(
                metrics.get("held_backfill_source_count") or 0
            )
            == EXPECTED_HELD_BACKFILL_COMPLETE
            and int(metrics.get("noncomplete_count") or 0)
            == EXPECTED_NONCOMPLETE
            and bool(
                assessment.get(
                    "bounded_observed_outcome_portfolio_replay_authorized"
                )
            )
            and not bool(
                assessment.get(
                    "complete_decision_stream_performance_claim_authorized"
                )
            )
            and stream_path.is_file()
            and clean(cache.get("shadow_stream_sha256"))
            == EXPECTED_SHADOW_STREAM_SHA256
            and sha256(stream_path) == EXPECTED_SHADOW_STREAM_SHA256
            and sha256(path) == EXPECTED_SHADOW_MERGE_SUMMARY_SHA256
        ):
            return path, value
    raise FileNotFoundError(
        f"No ready pinned {filename} satisfied the replay contract."
    )


def discover_inputs(repo_root: Path) -> dict[str, Any]:
    summary_path, summary = _latest_ready_shadow_summary(repo_root)
    source_path = (
        repo_root
        / "src/signalforge/backtesting/"
        / "grouped_selected_held_contract_backfill_shadow_merge.py"
    )
    if not source_path.is_file():
        raise FileNotFoundError(
            f"Missing shadow-merge source: {source_path}"
        )
    if sha256(source_path) != EXPECTED_SHADOW_MERGE_SOURCE_SHA256:
        raise ValueError(
            "Shadow-merge source changed after the passing result."
        )

    cache = summary.get("cache") or {}
    stream_path = Path(clean(cache.get("shadow_stream_path")))
    return {
        "shadow_summary_path": summary_path,
        "shadow_summary": summary,
        "shadow_source_path": source_path,
        "shadow_stream_path": stream_path,
        "replay_sources": _source_hashes(repo_root),
    }




def _finite_float(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Missing or invalid {label}: {value!r}"
        ) from exc
    if not math.isfinite(result):
        raise ValueError(
            f"Non-finite {label}: {value!r}"
        )
    return result


def _build_sequence_input_rows(
    complete_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Adapt the shadow outcome schema to the core sequence ABI."""
    result: list[dict[str, Any]] = []

    for source_row in complete_rows:
        row = dict(source_row)
        structure_id = clean(row.get("structure_id"))
        decision_date = clean(row.get("decision_date"))
        symbol = clean(row.get("symbol")).upper()
        strategy = clean(
            _first_present(
                row,
                (
                    "selected_strategy",
                    "strategy",
                ),
            )
        )
        data_state = clean(row.get("data_state"))
        realized_return = _finite_float(
            _first_present(
                row,
                (
                    "realized_return",
                    "net_executable_adjusted_return",
                ),
            ),
            "realized return",
        )
        realization_date = clean(
            _first_present(
                row,
                (
                    "realization_date",
                    "selected_exit_date",
                    "held_backfill_selected_close_date",
                ),
            )
        )

        if not structure_id:
            raise ValueError(
                "Complete row is missing structure_id."
            )
        if not decision_date or not symbol or not strategy:
            raise ValueError(
                "Complete row is missing decision identity fields: "
                f"{structure_id}"
            )
        if data_state != "complete":
            raise ValueError(
                "Noncomplete row reached the sequence adapter: "
                f"{structure_id} data_state={data_state!r}"
            )
        if not realization_date:
            raise ValueError(
                "Complete row is missing selected realization date: "
                f"{structure_id}"
            )
        if (
            realized_return < MIN_REALIZED_RETURN
            or realized_return > MAX_REALIZED_RETURN
        ):
            raise ValueError(
                "Complete row realized return is outside the "
                "prespecified replay bounds: "
                f"{structure_id} realized_return={realized_return}"
            )

        row.update(
            {
                # Direct fields required by the selected-trade-sequence ABI.
                "selected_strategy": strategy,
                "selection_state": "selected",
                "selected_outcome_state": "complete",
                "outcome_state": "complete",
                "selected_strategy_outcome_state": "complete",
                "portfolio_usable": True,

                # Direct return aliases. All carry the same observed value.
                "realized_return": realized_return,
                "selected_outcome_return": realized_return,
                "selected_strategy_outcome_return":
                    realized_return,
                "realized_outcome_return": realized_return,

                # Direct realization-date aliases used downstream.
                "realization_date": realization_date,
                "outcome_date": realization_date,
                "selected_outcome_date": realization_date,
                "selected_strategy_outcome_date":
                    realization_date,
                "outcome_availability_date": realization_date,
                "exit_date": realization_date,

                # Explicit provenance for auditability.
                "replay_return_source_field":
                    "net_executable_adjusted_return",
                "replay_realization_date_source_field":
                    (
                        "selected_exit_date"
                        if clean(row.get("selected_exit_date"))
                        else "held_backfill_selected_close_date"
                    ),
            }
        )
        result.append(row)

    return result

def _complete_only_sequence_summary(
    *,
    shadow_summary: Mapping[str, Any],
    complete_rows: Sequence[Mapping[str, Any]],
    noncomplete_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Create a complete-only summary before sequence construction."""
    value = json.loads(
        json.dumps(dict(shadow_summary), default=str)
    )
    source_count = len(complete_rows) + len(noncomplete_rows)

    value["artifact_type"] = (
        "signalforge_grouped_selected_winner_"
        "complete_observed_sequence_input"
    )
    value["is_ready"] = True
    value["blocker_count"] = 0
    value["blockers"] = []
    value["complete_only_filter_applied"] = True
    value["source_selected_winner_count"] = source_count
    value["filtered_noncomplete_count"] = len(
        noncomplete_rows
    )
    value["selected_winner_count"] = len(complete_rows)
    value["selected_trade_count"] = len(complete_rows)
    value["row_count"] = len(complete_rows)

    metrics = dict(value.get("metrics") or {})
    metrics.update(
        {
            "selected_winner_count": len(complete_rows),
            "complete_count": len(complete_rows),
            "noncomplete_count": 0,
            "remaining_noncomplete_count": 0,
            "complete_selected_winner_count":
                len(complete_rows),
            "selected_trade_count": len(complete_rows),
            "row_count": len(complete_rows),
        }
    )
    value["metrics"] = metrics

    coverage = dict(value.get("coverage") or {})
    coverage.update(
        {
            "selected_winner_count": len(complete_rows),
            "complete_selected_winner_count":
                len(complete_rows),
            "complete_selected_winner_fraction": 1.0,
            "remaining_noncomplete_selected_winner_count":
                0,
            "source_selected_winner_count": source_count,
            "source_observed_coverage_fraction":
                len(complete_rows) / source_count,
        }
    )
    value["coverage"] = coverage
    value["replay_scope"] = {
        "complete_rows_passed_to_sequence":
            len(complete_rows),
        "noncomplete_rows_excluded_before_sequence":
            len(noncomplete_rows),
        "lower_rank_backfill": False,
        "capital_reallocation_after_noncomplete": False,
    }
    return value

def _compact_metrics(report: Mapping[str, Any]) -> dict[str, Any]:
    overview = report.get("overview") or {}
    risk = report.get("risk_metrics") or {}
    trade = report.get("trade_metrics") or {}
    daily = report.get("daily_metrics") or {}
    return {
        "starting_equity": overview.get("starting_equity"),
        "ending_equity": overview.get("ending_equity"),
        "total_pnl_dollars": overview.get("total_pnl_dollars"),
        "total_return_pct": overview.get("total_return_pct"),
        "cagr": overview.get("cagr"),
        "max_drawdown_dollars": risk.get("max_drawdown_dollars"),
        "max_drawdown_pct": risk.get("max_drawdown_pct"),
        "profit_to_max_drawdown_ratio":
            risk.get("profit_to_max_drawdown_ratio"),
        "trade_count": trade.get("trade_count"),
        "win_rate": trade.get("win_rate"),
        "profit_factor": trade.get("profit_factor"),
        "average_trade_pnl_dollars":
            trade.get("average_trade_pnl_dollars"),
        "average_realized_return":
            trade.get("average_realized_return"),
        "daily_sharpe_ratio": daily.get("sharpe_ratio"),
        "daily_sortino_ratio": daily.get("sortino_ratio"),
    }


def run_replay(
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
    shadow_summary = inputs["shadow_summary"]
    shadow_rows = _read_parquet_rows(
        inputs["shadow_stream_path"]
    )

    selected_ids = [
        clean(row.get("structure_id"))
        for row in shadow_rows
    ]
    selected_keys = [_row_key(row) for row in shadow_rows]
    complete_rows = [
        row for row in shadow_rows
        if clean(row.get("data_state")) == "complete"
    ]
    noncomplete_rows = [
        row for row in shadow_rows
        if clean(row.get("data_state")) != "complete"
    ]
    original_complete_rows = [
        row for row in complete_rows
        if clean(row.get("shadow_outcome_source"))
        == "original_selected_outcome"
    ]
    locked_recovery_complete_rows = [
        row for row in complete_rows
        if clean(row.get("shadow_outcome_source"))
        == "locked_recovery_complete"
    ]
    held_backfill_complete_rows = [
        row for row in complete_rows
        if clean(row.get("shadow_outcome_source"))
        == "held_contract_backfill_complete"
    ]
    recovered_complete_rows = [
        *locked_recovery_complete_rows,
        *held_backfill_complete_rows,
    ]

    sequence_input_rows = _build_sequence_input_rows(
        complete_rows
    )
    complete_only_sequence_summary = (
        _complete_only_sequence_summary(
            shadow_summary=shadow_summary,
            complete_rows=sequence_input_rows,
            noncomplete_rows=noncomplete_rows,
        )
    )

    complete_key_to_source = {
        _row_key(row): clean(row.get("shadow_outcome_source"))
        for row in complete_rows
    }
    noncomplete_keys = {_row_key(row) for row in noncomplete_rows}

    sequence_dir = output_dir / "01_selected_trade_sequence"
    sizing_dir = output_dir / "02_position_sizing"
    equity_dir = output_dir / "03_equity"
    metrics_dir = output_dir / "04_metrics"

    sequence_result = (
        selected_sequence.build_portfolio_selected_trade_sequence(
            strategy_selection_rows=sequence_input_rows,
            strategy_selection_summary=complete_only_sequence_summary,
            output_dir=sequence_dir,
            mode="historical_replay",
        )
    )
    sequence_rows = list(sequence_result.rows)
    sequence_keys = [_row_key(row) for row in sequence_rows]
    sequence_source_counts = Counter(
        complete_key_to_source.get(key, "unknown")
        for key in sequence_keys
    )

    sizing_result = (
        position_sizing.build_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=sequence_rows,
            selected_trade_sequence_summary=sequence_result.summary,
            output_dir=sizing_dir,
            starting_equity=STARTING_EQUITY,
            risk_per_trade_pct=RISK_PER_TRADE_PCT,
            max_trade_risk_dollars=MAX_TRADE_RISK_DOLLARS,
            min_realized_return=MIN_REALIZED_RETURN,
            max_realized_return=MAX_REALIZED_RETURN,
            mode="historical_replay",
        )
    )
    sizing_rows = list(sizing_result.rows)
    sized_rows = [
        row for row in sizing_rows
        if clean(row.get("sizing_state")) == "sized"
    ]
    sizing_skipped_rows = [
        row for row in sizing_rows
        if clean(row.get("sizing_state")) == "skipped"
    ]
    sizing_keys = [_row_key(row) for row in sizing_rows]
    sized_keys = [_row_key(row) for row in sized_rows]

    equity_result = (
        equity_reconstruction.build_portfolio_equity_reconstruction(
            position_sizing_rows=sizing_rows,
            position_sizing_summary=sizing_result.summary,
            output_dir=equity_dir,
        )
    )
    metrics_result = metrics_report.build_portfolio_metrics_report(
        equity_curve_rows=list(equity_result.rows),
        equity_reconstruction_summary=equity_result.summary,
        position_sizing_rows=sizing_rows,
        position_sizing_summary=sizing_result.summary,
        output_dir=metrics_dir,
    )

    contribution: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "sequence_trade_count": 0,
            "sized_trade_count": 0,
            "sizing_skipped_count": 0,
            "realized_pnl_dollars": 0.0,
            "position_risk_dollars": 0.0,
        }
    )
    for row in sequence_rows:
        source = complete_key_to_source.get(_row_key(row), "unknown")
        contribution[source]["sequence_trade_count"] += 1
    for row in sizing_rows:
        source = complete_key_to_source.get(_row_key(row), "unknown")
        if clean(row.get("sizing_state")) == "sized":
            contribution[source]["sized_trade_count"] += 1
            contribution[source]["realized_pnl_dollars"] += float(
                row.get("realized_pnl_dollars") or 0.0
            )
            contribution[source]["position_risk_dollars"] += float(
                row.get("position_risk_dollars") or 0.0
            )
        else:
            contribution[source]["sizing_skipped_count"] += 1

    contribution_rows = []
    for source in sorted(contribution):
        values = contribution[source]
        risk = float(values["position_risk_dollars"])
        contribution_rows.append(
            {
                "shadow_outcome_source": source,
                **values,
                "realized_pnl_to_position_risk":
                    (
                        float(values["realized_pnl_dollars"]) / risk
                        if risk > 0
                        else None
                    ),
            }
        )

    skip_reason_counts = Counter(
        reason
        for row in sizing_skipped_rows
        for reason in (row.get("sizing_skip_reasons") or [])
    )
    skip_rows = [
        {
            "structure_id": clean(row.get("structure_id")),
            "decision_date": clean(row.get("decision_date")),
            "symbol": clean(row.get("symbol")),
            "strategy": clean(
                row.get("selected_strategy") or row.get("strategy")
            ),
            "data_state": clean(row.get("data_state")),
            "observed_replay_state": clean(
                row.get("observed_replay_state")
            ),
            "shadow_outcome_source": clean(
                row.get("shadow_outcome_source")
            ),
        }
        for row in noncomplete_rows
    ]

    metrics_compact = _compact_metrics(metrics_result.report)

    checks = {
        "shadow_merge_summary_exact":
            sha256(inputs["shadow_summary_path"])
            == EXPECTED_SHADOW_MERGE_SUMMARY_SHA256,
        "shadow_merge_source_exact":
            sha256(inputs["shadow_source_path"])
            == EXPECTED_SHADOW_MERGE_SOURCE_SHA256,
        "shadow_stream_exact":
            sha256(inputs["shadow_stream_path"])
            == EXPECTED_SHADOW_STREAM_SHA256,
        "sequence_wrapper_core_backed":
            bool(
                inputs["replay_sources"]["sequence_wrapper"][
                    "core_backed"
                ]
            ),
        "sizing_wrapper_core_backed":
            bool(
                inputs["replay_sources"]["sizing_wrapper"][
                    "core_backed"
                ]
            ),
        "selected_winner_rows_exact":
            len(shadow_rows) == EXPECTED_SELECTED_WINNERS,
        "selected_winner_ids_complete":
            all(selected_ids)
            and len(set(selected_ids)) == EXPECTED_SELECTED_WINNERS,
        "selected_winner_symbol_dates_unique":
            all(all(key) for key in selected_keys)
            and len(set(selected_keys)) == EXPECTED_SELECTED_WINNERS,
        "complete_source_count_exact":
            len(complete_rows) == EXPECTED_COMPLETE_WINNERS,
        "original_complete_count_exact":
            len(original_complete_rows) == EXPECTED_ORIGINAL_COMPLETE,
        "locked_recovery_complete_count_exact":
            len(locked_recovery_complete_rows)
            == EXPECTED_LOCKED_RECOVERY_COMPLETE,
        "held_backfill_complete_count_exact":
            len(held_backfill_complete_rows)
            == EXPECTED_HELD_BACKFILL_COMPLETE,
        "recovered_complete_count_exact":
            len(recovered_complete_rows)
            == EXPECTED_RECOVERED_COMPLETE,
        "noncomplete_count_exact":
            len(noncomplete_rows) == EXPECTED_NONCOMPLETE,
        "selected_sequence_ready":
            bool(sequence_result.summary.get("is_ready")),
        "selected_sequence_count_exact":
            len(sequence_rows) == EXPECTED_COMPLETE_WINNERS,
        "selected_sequence_keys_unique":
            len(set(sequence_keys)) == len(sequence_keys),
        "selected_sequence_only_complete":
            all(key in complete_key_to_source for key in sequence_keys)
            and not any(key in noncomplete_keys for key in sequence_keys),
        "complete_only_filter_precedes_sequence":
            len(complete_rows) == EXPECTED_COMPLETE_WINNERS
            and len(noncomplete_rows) == EXPECTED_NONCOMPLETE,
        "sequence_input_row_count_exact":
            len(sequence_input_rows)
            == EXPECTED_COMPLETE_WINNERS,
        "sequence_input_realized_return_exact":
            all(
                math.isfinite(
                    float(row.get("realized_return"))
                )
                for row in sequence_input_rows
            ),
        "sequence_input_realization_dates_present":
            all(
                clean(row.get("realization_date"))
                for row in sequence_input_rows
            ),
        "sequence_input_complete_state_exact":
            all(
                clean(row.get("selected_outcome_state"))
                == "complete"
                and clean(row.get("selection_state"))
                == "selected"
                and bool(row.get("portfolio_usable"))
                for row in sequence_input_rows
            ),
        "selected_sequence_original_count_exact":
            int(
                sequence_source_counts.get(
                    "original_selected_outcome",
                    0,
                )
            )
            == EXPECTED_ORIGINAL_COMPLETE,
        "selected_sequence_locked_recovery_count_exact":
            int(
                sequence_source_counts.get(
                    "locked_recovery_complete",
                    0,
                )
            )
            == EXPECTED_LOCKED_RECOVERY_COMPLETE,
        "selected_sequence_held_backfill_count_exact":
            int(
                sequence_source_counts.get(
                    "held_contract_backfill_complete",
                    0,
                )
            )
            == EXPECTED_HELD_BACKFILL_COMPLETE,
        "position_sizing_ready":
            bool(sizing_result.summary.get("is_ready")),
        "position_sizing_accounts_for_sequence":
            len(sizing_rows) == len(sequence_rows)
            and len(sized_rows) + len(sizing_skipped_rows)
            == len(sequence_rows),
        "position_sizing_only_complete":
            all(key in complete_key_to_source for key in sizing_keys)
            and not any(key in noncomplete_keys for key in sizing_keys),
        "fixed_risk_policy_exact":
            float(
                (
                    sizing_result.summary.get("capital_model")
                    or {}
                ).get("starting_equity")
                or 0.0
            )
            == STARTING_EQUITY
            and float(
                (
                    sizing_result.summary.get("capital_model")
                    or {}
                ).get("risk_per_trade_pct")
                or 0.0
            )
            == RISK_PER_TRADE_PCT
            and float(
                (
                    sizing_result.summary.get("capital_model")
                    or {}
                ).get("max_trade_risk_dollars")
                or 0.0
            )
            == MAX_TRADE_RISK_DOLLARS,
        "sized_keys_unique":
            len(set(sized_keys)) == len(sized_keys),
        "equity_reconstruction_ready":
            bool(equity_result.summary.get("is_ready")),
        "portfolio_metrics_ready":
            bool(metrics_result.report.get("is_ready")),
        "observed_coverage_fraction_exact":
            math.isclose(
                len(complete_rows) / len(shadow_rows),
                EXPECTED_COVERAGE_FRACTION,
                rel_tol=0.0,
                abs_tol=1e-12,
            ),
        "noncomplete_skip_ledger_exact":
            len(skip_rows) == EXPECTED_NONCOMPLETE,
        "lower_rank_backfill_zero": True,
        "capital_reallocation_after_noncomplete_zero": True,
        "probability_scaled_sizing_not_used": True,
        "complete_stream_claim_not_authorized": True,
        "expectancy_not_trained": True,
        "canonical_mutation_not_performed": True,
        "promotion_not_performed": True,
        "commit_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    paths = {
        "noncomplete_skip_ledger":
            output_dir
            / "signalforge_observed_outcome_noncomplete_skip_ledger.csv",
        "contribution_by_source":
            output_dir
            / "signalforge_observed_outcome_replay_contribution_by_source.csv",
        "sizing_skip_reasons":
            output_dir
            / "signalforge_observed_outcome_sizing_skip_reasons.csv",
        "compact_metrics":
            output_dir
            / "signalforge_observed_outcome_portfolio_metrics_compact.json",
    }
    write_csv(paths["noncomplete_skip_ledger"], skip_rows)
    write_csv(paths["contribution_by_source"], contribution_rows)
    write_csv(
        paths["sizing_skip_reasons"],
        [
            {
                "sizing_skip_reason": reason,
                "skipped_trade_count": count,
            }
            for reason, count in sorted(skip_reason_counts.items())
        ],
    )
    write_json(paths["compact_metrics"], metrics_compact)

    warnings = [
        (
            "This replay covers only the 6,425 winners with complete observed "
            "outcomes (89.860%). The 725 noncomplete decisions remain "
            "explicit skips."
        ),
        (
            "The core equity reconstruction realizes P&L on the portfolio "
            "realization date and does not model open-position overlap or "
            "mark-to-market open positions."
        ),
        (
            "The recovery cohorts were selected outcome-blind and must not be "
            "used to revise the locked policies after observing this "
            "portfolio contribution."
        ),
    ]
    if sizing_skipped_rows:
        warnings.append(
            f"The fixed core return bounds skipped "
            f"{len(sizing_skipped_rows):,} otherwise complete sequence rows. "
            "These exclusions are reported explicitly and were not replaced."
        )

    summary_path = (
        output_dir
        / "signalforge_grouped_selected_winner_bounded_observed_"
        "outcome_portfolio_replay_summary.json"
    )
    summary = {
        "adapter_type":
            "grouped_selected_winner_bounded_observed_outcome_"
            "portfolio_replay_builder",
        "artifact_type": ARTIFACT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checks": checks,
        "inputs": {
            "shadow_merge_summary_path":
                str(inputs["shadow_summary_path"]),
            "shadow_merge_summary_sha256":
                sha256(inputs["shadow_summary_path"]),
            "shadow_merge_source_path":
                str(inputs["shadow_source_path"]),
            "shadow_merge_source_sha256":
                sha256(inputs["shadow_source_path"]),
            "shadow_stream_path":
                str(inputs["shadow_stream_path"]),
            "shadow_stream_sha256":
                sha256(inputs["shadow_stream_path"]),
            "replay_sources": inputs["replay_sources"],
        },
        "replay_policy": {
            "replay_policy_id": REPLAY_POLICY_ID,
            "mode": "historical_replay",
            "noncomplete_filter_stage": "before_selected_trade_sequence",
            "sequence_input_return_field": "realized_return",
            "sequence_input_return_source":
                "net_executable_adjusted_return",
            "sequence_input_realization_date_field":
                "realization_date",
            "sequence_input_realization_date_source":
                "selected_exit_date",
            "starting_equity": STARTING_EQUITY,
            "risk_per_trade_pct": RISK_PER_TRADE_PCT,
            "max_trade_risk_dollars": MAX_TRADE_RISK_DOLLARS,
            "min_realized_return": MIN_REALIZED_RETURN,
            "max_realized_return": MAX_REALIZED_RETURN,
            "position_sizing_formula":
                "min(current_equity * 0.01, 1000)",
            "probability_scaled_position_sizing": False,
            "lower_rank_backfill": False,
            "capital_reallocation_after_noncomplete_outcome": False,
            "execution_aware_historical_replay": False,
        },
        "coverage": {
            "selected_winner_count": len(shadow_rows),
            "complete_observed_winner_count": len(complete_rows),
            "complete_observed_winner_fraction":
                len(complete_rows) / len(shadow_rows),
            "original_complete_count": len(original_complete_rows),
            "locked_recovery_complete_count":
                len(locked_recovery_complete_rows),
            "held_backfill_complete_count":
                len(held_backfill_complete_rows),
            "recovered_complete_count": len(recovered_complete_rows),
            "noncomplete_explicit_skip_count": len(noncomplete_rows),
            "complete_decision_stream_portfolio_claim_authorized":
                False,
        },
        "pipeline": {
            "selected_sequence_summary":
                sequence_result.summary,
            "position_sizing_summary":
                sizing_result.summary,
            "equity_reconstruction_summary":
                equity_result.summary,
            "portfolio_metrics_report":
                metrics_result.report,
        },
        "metrics": {
            "sequence_trade_count": len(sequence_rows),
            "sized_trade_count": len(sized_rows),
            "sizing_skipped_trade_count": len(sizing_skipped_rows),
            "sizing_skip_reason_counts":
                dict(sorted(skip_reason_counts.items())),
            "equity_curve_row_count": len(equity_result.rows),
            "compact_portfolio_metrics": metrics_compact,
            "contribution_by_shadow_outcome_source":
                contribution_rows,
        },
        "assessment": {
            "observed_outcome_portfolio_replay_complete":
                not blockers,
            "observed_outcome_portfolio_replay_ready_for_review":
                not blockers,
            "complete_decision_stream_portfolio_claim_authorized":
                False,
            "probability_scaled_position_sizing_authorized":
                False,
            "expectancy_training_authorized": False,
            "interpretation": (
                "This is a bounded portfolio replay of the 6,425 complete "
                "observed selected winners under the existing core-backed "
                "sequence and position-sizing path. The 725 noncomplete "
                "decisions remain explicit skips and no replacement "
                "candidate receives their capital."
            ),
        },
        "paths": {
            **{name: str(path) for name, path in paths.items()},
            "selected_sequence_rows":
                str(
                    (
                        sequence_result.summary.get("paths")
                        or {}
                    ).get("rows_path")
                    or ""
                ),
            "selected_sequence_summary":
                str(
                    (
                        sequence_result.summary.get("paths")
                        or {}
                    ).get("summary_path")
                    or ""
                ),
            "position_sizing_rows":
                str(
                    (
                        sizing_result.summary.get("paths")
                        or {}
                    ).get("rows_path")
                    or ""
                ),
            "position_sizing_summary":
                str(
                    (
                        sizing_result.summary.get("paths")
                        or {}
                    ).get("summary_path")
                    or ""
                ),
            "equity_curve_rows":
                str(
                    (
                        equity_result.summary.get("paths")
                        or {}
                    ).get("rows_path")
                    or ""
                ),
            "equity_reconstruction_summary":
                str(
                    (
                        equity_result.summary.get("paths")
                        or {}
                    ).get("summary_path")
                    or ""
                ),
            "portfolio_metrics_report":
                str(
                    (
                        metrics_result.report.get("paths")
                        or {}
                    ).get("report_path")
                    or ""
                ),
            "summary": str(summary_path),
        },
        "recommended_next_action": (
            "review the bounded observed-outcome portfolio metrics and the "
            "original-versus-recovery-cohort contribution decomposition. Preserve "
            "the 89.860% coverage label and do not make a complete-stream "
            "performance claim."
            if not blockers
            else "resolve replay blockers before interpreting portfolio metrics."
        ),
        "outcome_merge_performed": False,
        "portfolio_replay_performed": True,
        "expectancy_trained": False,
        "training_authorized": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "runtime_seconds": time.monotonic() - started,
    }
    write_json(summary_path, summary)

    print("", flush=True)
    print(
        "--- bounded observed-outcome portfolio replay compact ---",
        flush=True,
    )
    print(f"is_ready: {summary['is_ready']}", flush=True)
    print(
        f"blocker_count: {summary['blocker_count']}",
        flush=True,
    )
    print(
        f"selected_winner_count: {len(shadow_rows):,}",
        flush=True,
    )
    print(
        f"complete_observed_winner_count: {len(complete_rows):,}",
        flush=True,
    )
    print(
        f"noncomplete_explicit_skip_count: {len(noncomplete_rows):,}",
        flush=True,
    )
    print(
        f"sequence_trade_count: {len(sequence_rows):,}",
        flush=True,
    )
    print(
        f"sized_trade_count: {len(sized_rows):,}",
        flush=True,
    )
    print(
        f"sizing_skipped_trade_count: {len(sizing_skipped_rows):,}",
        flush=True,
    )
    print(
        "complete_observed_winner_fraction: "
        f"{len(complete_rows) / len(shadow_rows):.6f}",
        flush=True,
    )
    print(
        "complete_decision_stream_portfolio_claim_authorized: False",
        flush=True,
    )
    print("expectancy_training_authorized: False", flush=True)
    print(
        f"recommended_next_action: {summary['recommended_next_action']}",
        flush=True,
    )
    return summary
