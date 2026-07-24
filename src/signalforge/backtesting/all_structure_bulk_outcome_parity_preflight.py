from __future__ import annotations

import csv
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = "signalforge_all_structure_bulk_outcome_parity_preflight.v2"
EXPECTED_STRUCTURES = 6_023_199
EXPECTED_LEGS = 17_596_253
EXPECTED_CONTROLS = 77_470
EXPECTED_BASELINE_ROWS = 63_094
EXPECTED_BASELINE_COMPLETE = 48_494
EXPECTED_BASELINE_MISSING_COMMON_DATE = 14_600
POLICY_ID = "scheduled_close_common_date.planning_25pct_fees.v1"
PLANNING_POLICY_ID = "planning_25pct_adverse_half_spread_fees_v1"
SAMPLE_SIZE = 100_000


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[Mapping[str, Any]]) -> None:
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


def parquet_glob(root: Path, table: str) -> str:
    return str((root / "parquet" / table / "**" / "*.parquet").resolve()).replace("\\", "/")


def discover_structure_summary(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_all_rule_compliant_structure_universe_materialization_summary.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        cache_root = Path(clean((summary.get("cache") or {}).get("cache_root")))
        if (
            summary.get("is_ready") is True
            and int(summary.get("blocker_count") or 0) == 0
            and int(summary.get("materialized_structure_row_count") or 0) == EXPECTED_STRUCTURES
            and int(summary.get("materialized_leg_row_count") or 0) == EXPECTED_LEGS
            and int(summary.get("current_control_materialized_count") or 0) == EXPECTED_CONTROLS
            and int(summary.get("current_control_missing_count") or 0) == 0
            and cache_root.is_dir()
            and (cache_root / "parquet" / "structures").is_dir()
            and (cache_root / "parquet" / "legs").is_dir()
        ):
            return path, summary
    raise FileNotFoundError("No ready reconciled all-structure universe was found.")


def discover_continuity_summary(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_continuity_cache_validation_summary.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        quotes = Path(clean((summary.get("paths") or {}).get("quotes_valid")))
        if summary.get("is_ready") is True and int(summary.get("blocker_count") or 0) == 0 and quotes.is_file():
            return path, summary
    raise FileNotFoundError("No ready validated continuity cache was found.")


def discover_clean_rebuild_summary(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_scheduled_close_common_date_rebuild_summary.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        rows = Path(clean((summary.get("paths") or {}).get("scheduled_rows_path")))
        if summary.get("is_ready") is True and int(summary.get("blocker_count") or 0) == 0 and rows.is_file():
            return path, summary
    raise FileNotFoundError("No ready clean package-level scheduled-close rebuild was found.")


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"Expected object at {path}:{line_number}")
            yield value


def source_candidate_id(row: Mapping[str, Any]) -> str:
    for key in (
        "source_strategy_candidate_id",
        "strategy_candidate_id",
        "candidate_row_id",
        "source_candidate_id",
    ):
        value = clean(row.get(key))
        if value:
            return value
    return ""


def _planning_outcome(row: Mapping[str, Any]) -> Mapping[str, Any]:
    outcomes = row.get("execution_policy_outcomes")
    if isinstance(outcomes, Mapping):
        value = outcomes.get(PLANNING_POLICY_ID)
        if isinstance(value, Mapping):
            return value
    return row


def project_clean_rebuild_baseline(row: Mapping[str, Any]) -> dict[str, Any]:
    """Project a clean rebuild row onto the actual package-policy control contract.

    Rows excluded because no target-through-forward common date exists retain their
    legacy outcome payload for audit provenance.  That retained payload is not a
    scheduled-close package outcome and must not be treated as the baseline result.
    """
    planning = _planning_outcome(row)
    top_level_state = clean(row.get("data_state"))
    planning_state = clean(planning.get("data_state"))
    effective_state = top_level_state or planning_state
    rebuild_applied = row.get("package_common_date_rebuild_applied") is True

    selected_exit_date = ""
    if rebuild_applied:
        selected_exit_date = clean(row.get("outcome_date") or row.get("outcome_availability_date"))[:10]
    elif effective_state == "partial_common_date_quote_lookup_incomplete":
        selected_exit_date = clean(row.get("selected_package_quote_date"))[:10]

    use_economics = effective_state == "complete"
    economics = planning if use_economics else {}
    return {
        "source_strategy_candidate_id": source_candidate_id(row),
        "outcome_date": selected_exit_date or None,
        "data_state": effective_state,
        "adjusted_return": number(economics.get("net_executable_adjusted_return") or row.get("strategy_adjusted_return")) if use_economics else None,
        "net_pnl_dollars": number(economics.get("net_pnl_per_contract_dollars") or row.get("strategy_net_pnl_per_contract_dollars")) if use_economics else None,
        "entry_exec_debit": number(economics.get("entry_net_executable_debit") or row.get("entry_net_executable_debit")) if use_economics else None,
        "exit_exec_value": number(economics.get("exit_strategy_executable_value") or row.get("exit_strategy_executable_value")) if use_economics else None,
        "fee_dollars": number(economics.get("round_trip_fees_per_contract_dollars") or row.get("round_trip_fees_per_contract_dollars")) if use_economics else None,
        "legacy_complete_payload_ignored": effective_state != "complete" and planning_state == "complete",
    }


def load_baseline(connection: Any, path: Path) -> dict[str, Any]:
    connection.execute(
        """
        CREATE TABLE baseline (
            source_strategy_candidate_id VARCHAR,
            outcome_date DATE,
            data_state VARCHAR,
            adjusted_return DOUBLE,
            net_pnl_dollars DOUBLE,
            entry_exec_debit DOUBLE,
            exit_exec_value DOUBLE,
            fee_dollars DOUBLE
        )
        """
    )
    rows: list[tuple[Any, ...]] = []
    count = 0
    missing_id = 0
    selected_date_count = 0
    legacy_complete_payload_ignored_count = 0
    state_counts: dict[str, int] = {}
    for row in iter_jsonl(path):
        count += 1
        projected = project_clean_rebuild_baseline(row)
        candidate = clean(projected["source_strategy_candidate_id"])
        if not candidate:
            missing_id += 1
        state = clean(projected["data_state"])
        state_counts[state] = state_counts.get(state, 0) + 1
        selected_date_count += int(projected["outcome_date"] is not None)
        legacy_complete_payload_ignored_count += int(bool(projected["legacy_complete_payload_ignored"]))
        rows.append(
            (
                candidate,
                projected["outcome_date"],
                state,
                projected["adjusted_return"],
                projected["net_pnl_dollars"],
                projected["entry_exec_debit"],
                projected["exit_exec_value"],
                projected["fee_dollars"],
            )
        )
        if len(rows) >= 5000:
            connection.executemany("INSERT INTO baseline VALUES (?,?,?,?,?,?,?,?)", rows)
            rows.clear()
    if rows:
        connection.executemany("INSERT INTO baseline VALUES (?,?,?,?,?,?,?,?)", rows)
    duplicate_count = int(
        connection.execute(
            "SELECT COALESCE(SUM(n-1),0)::BIGINT FROM (SELECT source_strategy_candidate_id, COUNT(*) n FROM baseline GROUP BY 1 HAVING COUNT(*)>1)"
        ).fetchone()[0]
    )
    return {
        "row_count": count,
        "missing_id_count": missing_id,
        "duplicate_id_count": duplicate_count,
        "state_counts": dict(sorted(state_counts.items())),
        "selected_exit_date_count": selected_date_count,
        "missing_selected_exit_date_count": count - selected_date_count,
        "legacy_complete_payload_ignored_count": legacy_complete_payload_ignored_count,
    }


def create_source_views(connection: Any, *, structure_cache: Path, quotes_path: Path) -> None:
    structures_glob = parquet_glob(structure_cache, "structures")
    legs_glob = parquet_glob(structure_cache, "legs")
    connection.execute(
        f"CREATE VIEW structures_all AS SELECT * FROM read_parquet({sql_literal(structures_glob)}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW legs_all AS SELECT * FROM read_parquet({sql_literal(legs_glob)}, hive_partitioning=true)"
    )
    connection.execute(
        f"CREATE VIEW quotes_valid AS SELECT * FROM read_parquet({sql_literal(quotes_path)})"
    )


def build_scope_tables(connection: Any, *, prefix: str, structure_filter_sql: str) -> None:
    connection.execute(
        f"""
        CREATE OR REPLACE TABLE {prefix}_structures AS
        SELECT s.*
          FROM structures_all s
         WHERE {structure_filter_sql}
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TABLE {prefix}_legs AS
        SELECT l.*
          FROM legs_all l
          JOIN {prefix}_structures s USING (structure_id)
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TABLE {prefix}_base AS
        WITH expiration_stats AS (
            SELECT structure_id,
                   MIN(expiration) AS earliest_expiration,
                   COUNT(DISTINCT expiration)::INTEGER AS expiration_count,
                   COUNT(*)::INTEGER AS observed_leg_count,
                   SUM(CASE WHEN lower(COALESCE(option_right,'')) IN ('call','c') THEN 1 ELSE 0 END)::INTEGER AS call_leg_count,
                   MIN(CASE WHEN lower(COALESCE(option_right,'')) IN ('call','c') THEN strike ELSE NULL END) AS call_min_strike,
                   MAX(CASE WHEN lower(COALESCE(option_right,'')) IN ('call','c') THEN strike ELSE NULL END) AS call_max_strike,
                   SUM(CASE WHEN lower(COALESCE(option_right,'')) IN ('put','p') THEN 1 ELSE 0 END)::INTEGER AS put_leg_count,
                   MIN(CASE WHEN lower(COALESCE(option_right,'')) IN ('put','p') THEN strike ELSE NULL END) AS put_min_strike,
                   MAX(CASE WHEN lower(COALESCE(option_right,'')) IN ('put','p') THEN strike ELSE NULL END) AS put_max_strike
              FROM {prefix}_legs
             GROUP BY structure_id
        )
        SELECT s.structure_id, s.source_strategy_candidate_id, s.symbol,
               s.decision_date, s.decision_year, s.strategy, s.holding_period_days,
               s.lifecycle_policy_id, s.selected_leg_count, s.entry_net_mid_debit,
               s.entry_net_mid_credit, s.is_current_control,
               s.decision_date + s.holding_period_days * INTERVAL 1 DAY AS target_exit_date,
               e.earliest_expiration, e.expiration_count, e.observed_leg_count,
               CASE
                 WHEN e.call_leg_count >= 2 AND e.put_leg_count >= 2 THEN GREATEST(e.call_max_strike-e.call_min_strike, e.put_max_strike-e.put_min_strike)
                 WHEN e.call_leg_count >= 2 THEN e.call_max_strike-e.call_min_strike
                 WHEN e.put_leg_count >= 2 THEN e.put_max_strike-e.put_min_strike
                 ELSE NULL
               END AS defined_risk_width
          FROM {prefix}_structures s
          JOIN expiration_stats e USING (structure_id)
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TABLE {prefix}_leg_quotes AS
        SELECT DISTINCT l.structure_id, l.leg_index,
               q.layer_id, q.layer_type, q.source_path, q.quote_date,
               q.bid AS exit_bid, q.ask AS exit_ask, q.mid AS exit_mid
          FROM {prefix}_legs l
          JOIN {prefix}_base b USING (structure_id)
          JOIN quotes_valid q
            ON q.option_symbol_norm = upper(replace(COALESCE(l.option_symbol,''),' ',''))
         WHERE b.expiration_count = 1
           AND b.lifecycle_policy_id = '{POLICY_ID}'
           AND q.quote_date >= b.target_exit_date
           AND q.quote_date <= b.target_exit_date + INTERVAL 10 DAY
           AND q.quote_date <= b.earliest_expiration
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TABLE {prefix}_selected_exit AS
        WITH common_layers AS (
            -- A source layer is the executable provenance boundary. Individual legs may
            -- originate in different physical source files inside the same logical layer.
            -- The golden package-date audit therefore intersects on layer_id, not source_path.
            SELECT q.structure_id, q.quote_date, q.layer_id, q.layer_type,
                   MIN(q.source_path) AS representative_source_path,
                   COUNT(DISTINCT q.leg_index)::INTEGER AS leg_count
              FROM {prefix}_leg_quotes q
              JOIN {prefix}_base b USING (structure_id)
             GROUP BY q.structure_id, q.quote_date, q.layer_id, q.layer_type, b.selected_leg_count
            HAVING COUNT(DISTINCT q.leg_index) = b.selected_leg_count
        ), ranked AS (
            SELECT *,
                   ROW_NUMBER() OVER (
                       PARTITION BY structure_id
                       ORDER BY quote_date,
                                CASE layer_type
                                  WHEN 'execution_feature' THEN 0
                                  WHEN 'canonical_or_normalized' THEN 1
                                  WHEN 'raw_or_source_raw' THEN 2
                                  WHEN 'other_option_source' THEN 3
                                  ELSE 4 END,
                                layer_id
                   ) AS rn
              FROM common_layers
        )
        SELECT structure_id, quote_date AS selected_exit_date,
               layer_id AS selected_source_layer_id, layer_type AS selected_source_layer_type,
               representative_source_path AS selected_source_path
          FROM ranked
         WHERE rn = 1
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TABLE {prefix}_selected_leg_quotes AS
        SELECT * EXCLUDE (rn)
          FROM (
            SELECT l.structure_id, l.leg_index, l.action, l.quantity,
                   l.option_symbol, l.option_right, l.expiration, l.strike,
                   l.bid AS entry_bid, l.ask AS entry_ask, l.mid_price AS entry_mid,
                   q.exit_bid, q.exit_ask, q.exit_mid,
                   e.selected_exit_date, e.selected_source_layer_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY l.structure_id, l.leg_index
                       ORDER BY q.source_path
                   ) AS rn
              FROM {prefix}_legs l
              JOIN {prefix}_selected_exit e USING (structure_id)
              JOIN {prefix}_leg_quotes q
                ON q.structure_id=l.structure_id
               AND q.leg_index=l.leg_index
               AND q.quote_date=e.selected_exit_date
               AND q.layer_id=e.selected_source_layer_id
          )
         WHERE rn=1
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TABLE {prefix}_planning_outcomes AS
        WITH leg_calcs AS (
            SELECT q.structure_id, q.leg_index, q.selected_exit_date, q.selected_source_layer_id,
                   lower(q.action) AS action,
                   ABS(COALESCE(q.quantity,1)) AS qty,
                   COALESCE(q.entry_mid,(q.entry_bid+q.entry_ask)/2.0) AS entry_mid,
                   q.exit_mid,
                   CASE WHEN lower(q.action)='buy'
                        THEN COALESCE(q.entry_mid,(q.entry_bid+q.entry_ask)/2.0) + 0.25*(q.entry_ask-COALESCE(q.entry_mid,(q.entry_bid+q.entry_ask)/2.0))
                        ELSE COALESCE(q.entry_mid,(q.entry_bid+q.entry_ask)/2.0) - 0.25*(COALESCE(q.entry_mid,(q.entry_bid+q.entry_ask)/2.0)-q.entry_bid)
                   END AS entry_fill,
                   CASE WHEN lower(q.action)='buy'
                        THEN q.exit_mid - 0.25*(q.exit_mid-q.exit_bid)
                        ELSE q.exit_mid + 0.25*(q.exit_ask-q.exit_mid)
                   END AS exit_fill,
                   GREATEST(
                     CASE WHEN COALESCE(q.entry_mid,(q.entry_bid+q.entry_ask)/2.0)>0 THEN (q.entry_ask-q.entry_bid)/COALESCE(q.entry_mid,(q.entry_bid+q.entry_ask)/2.0) ELSE NULL END,
                     CASE WHEN q.exit_mid>0 THEN (q.exit_ask-q.exit_bid)/q.exit_mid ELSE NULL END
                   ) AS leg_max_relative_spread
              FROM {prefix}_selected_leg_quotes q
        ), agg AS (
            SELECT structure_id,
                   MIN(selected_exit_date) AS selected_exit_date,
                   MIN(selected_source_layer_id) AS selected_source_layer_id,
                   COUNT(*)::INTEGER AS exit_leg_count,
                   SUM(CASE WHEN action='buy' THEN entry_fill*qty ELSE -entry_fill*qty END) AS entry_exec,
                   SUM(CASE WHEN action='buy' THEN exit_fill*qty ELSE -exit_fill*qty END) AS exit_exec_value,
                   SUM(2.0*GREATEST(1.0,0.75*qty)) AS fee_dollars,
                   MAX(leg_max_relative_spread) AS maximum_relative_spread
              FROM leg_calcs
             GROUP BY structure_id
        ), prelim AS (
            SELECT b.*, a.selected_exit_date, a.selected_source_layer_id, a.exit_leg_count,
                   a.entry_exec, a.exit_exec_value, a.fee_dollars, a.maximum_relative_spread,
                   CASE WHEN b.entry_net_mid_debit>0 THEN 'net_debit' ELSE 'net_credit' END AS price_kind,
                   ABS(a.entry_exec) AS executable_entry_price,
                   CASE
                     WHEN b.entry_net_mid_debit>0 THEN ABS(a.entry_exec)*100.0
                     WHEN b.entry_net_mid_debit<0 AND b.defined_risk_width IS NOT NULL AND b.defined_risk_width>ABS(a.entry_exec)
                       THEN (b.defined_risk_width-ABS(a.entry_exec))*100.0
                     ELSE NULL
                   END AS max_loss_dollars
              FROM {prefix}_base b
              LEFT JOIN agg a USING (structure_id)
        ), pnl AS (
            SELECT p.*,
                   (p.exit_exec_value-p.entry_exec)*100.0-p.fee_dollars AS raw_net_pnl_dollars,
                   CASE
                     WHEN p.price_kind='net_credit' THEN p.executable_entry_price*100.0-p.fee_dollars
                     WHEN p.price_kind='net_debit' AND p.strategy IN ('bull_call_debit_spread','bear_put_debit_spread')
                          AND p.defined_risk_width IS NOT NULL AND p.defined_risk_width>p.executable_entry_price
                       THEN (p.defined_risk_width-p.executable_entry_price)*100.0-p.fee_dollars
                     ELSE NULL
                   END AS maximum_theoretical_net_pnl_dollars
              FROM prelim p
        ), final_values AS (
            SELECT x.*,
                   CASE
                     WHEN x.max_loss_dollars IS NULL THEN NULL
                     ELSE LEAST(
                         CASE WHEN x.maximum_theoretical_net_pnl_dollars IS NULL THEN 1e308 ELSE x.maximum_theoretical_net_pnl_dollars END,
                         GREATEST(-x.max_loss_dollars-x.fee_dollars, x.raw_net_pnl_dollars)
                     )
                   END AS bounded_net_pnl_dollars
              FROM pnl x
        )
        SELECT structure_id, source_strategy_candidate_id, symbol, decision_date, decision_year,
               strategy, holding_period_days, lifecycle_policy_id, is_current_control,
               target_exit_date, earliest_expiration, expiration_count, selected_leg_count,
               selected_exit_date, selected_source_layer_id,
               CASE
                 WHEN expiration_count<>1 OR lifecycle_policy_id<>'{POLICY_ID}' THEN 'multi_expiration_contract_only'
                 WHEN selected_exit_date IS NULL THEN 'partial_missing_target_through_forward_common_date'
                 WHEN exit_leg_count<>selected_leg_count THEN 'partial_common_date_quote_lookup_incomplete'
                 WHEN entry_net_mid_debit IS NULL OR ABS(entry_net_mid_debit)<=1e-12 THEN 'partial_entry_midpoint_missing'
                 WHEN entry_net_mid_debit>0 AND entry_exec<=1e-12 THEN 'partial_execution_price_kind_flip'
                 WHEN entry_net_mid_debit<0 AND entry_exec>=-1e-12 THEN 'partial_execution_price_kind_flip'
                 WHEN max_loss_dollars IS NULL OR max_loss_dollars<=0 THEN 'partial_executable_risk_capital_missing'
                 ELSE 'complete'
               END AS data_state,
               entry_exec AS entry_net_executable_debit,
               exit_exec_value AS exit_strategy_executable_value,
               fee_dollars AS round_trip_fees_per_contract_dollars,
               bounded_net_pnl_dollars AS net_pnl_per_contract_dollars,
               max_loss_dollars+fee_dollars AS executable_risk_capital_per_contract_dollars,
               CASE WHEN max_loss_dollars IS NOT NULL AND max_loss_dollars+fee_dollars>0
                    THEN bounded_net_pnl_dollars/(max_loss_dollars+fee_dollars) ELSE NULL END AS net_executable_adjusted_return,
               maximum_relative_spread
          FROM final_values
        """
    )


def mismatch_sql(prefix: str, tolerance: float = 1e-9) -> str:
    return f"""
    WITH joined AS (
        SELECT b.*, p.structure_id, p.selected_exit_date, p.data_state AS computed_state,
               p.net_executable_adjusted_return AS computed_return,
               p.net_pnl_per_contract_dollars AS computed_pnl,
               p.entry_net_executable_debit AS computed_entry,
               p.exit_strategy_executable_value AS computed_exit,
               p.round_trip_fees_per_contract_dollars AS computed_fee
          FROM baseline b
          LEFT JOIN {prefix}_planning_outcomes p USING (source_strategy_candidate_id)
    )
    SELECT *,
           CASE WHEN structure_id IS NULL THEN 'missing_computed_control'
                WHEN outcome_date IS DISTINCT FROM selected_exit_date THEN 'selected_exit_date_mismatch'
                WHEN COALESCE(data_state,'')<>COALESCE(computed_state,'') THEN 'data_state_mismatch'
                WHEN ((adjusted_return IS NULL) <> (computed_return IS NULL))
                     OR (adjusted_return IS NOT NULL AND computed_return IS NOT NULL AND ABS(adjusted_return-computed_return)>{tolerance}) THEN 'adjusted_return_mismatch'
                WHEN ((net_pnl_dollars IS NULL) <> (computed_pnl IS NULL))
                     OR (net_pnl_dollars IS NOT NULL AND computed_pnl IS NOT NULL AND ABS(net_pnl_dollars-computed_pnl)>{tolerance}) THEN 'net_pnl_mismatch'
                WHEN ((entry_exec_debit IS NULL) <> (computed_entry IS NULL))
                     OR (entry_exec_debit IS NOT NULL AND computed_entry IS NOT NULL AND ABS(entry_exec_debit-computed_entry)>{tolerance}) THEN 'entry_executable_mismatch'
                WHEN ((exit_exec_value IS NULL) <> (computed_exit IS NULL))
                     OR (exit_exec_value IS NOT NULL AND computed_exit IS NOT NULL AND ABS(exit_exec_value-computed_exit)>{tolerance}) THEN 'exit_executable_mismatch'
                WHEN ((fee_dollars IS NULL) <> (computed_fee IS NULL))
                     OR (fee_dollars IS NOT NULL AND computed_fee IS NOT NULL AND ABS(fee_dollars-computed_fee)>{tolerance}) THEN 'fee_mismatch'
                ELSE NULL END AS mismatch_reason
      FROM joined
    """


def run_preflight(*, repo_root: Path, output_dir: Path) -> dict[str, Any]:
    import duckdb

    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    structure_summary_path, structure_summary = discover_structure_summary(repo_root)
    continuity_summary_path, continuity_summary = discover_continuity_summary(repo_root)
    rebuild_summary_path, rebuild_summary = discover_clean_rebuild_summary(repo_root)

    structure_cache = Path(clean(structure_summary["cache"]["cache_root"]))
    quotes_path = Path(clean(continuity_summary["paths"]["quotes_valid"]))
    baseline_path = Path(clean(rebuild_summary["paths"]["scheduled_rows_path"]))

    db_path = output_dir / "signalforge_all_structure_bulk_outcome_preflight.duckdb"
    if db_path.exists():
        db_path.unlink()
    connection = duckdb.connect(str(db_path))
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute("PRAGMA threads=4")
    create_source_views(connection, structure_cache=structure_cache, quotes_path=quotes_path)

    source_counts = connection.execute(
        """
        SELECT (SELECT COUNT(*) FROM structures_all)::BIGINT,
               (SELECT COUNT(*) FROM legs_all)::BIGINT,
               (SELECT COUNT(*) FROM structures_all WHERE is_current_control)::BIGINT
        """
    ).fetchone()

    baseline_stats = load_baseline(connection, baseline_path)

    print("[control] building package-level bulk exits and planning economics", flush=True)
    started = time.monotonic()
    build_scope_tables(connection, prefix="control", structure_filter_sql="is_current_control")
    control_seconds = time.monotonic() - started

    connection.execute(f"CREATE OR REPLACE TABLE control_mismatches AS {mismatch_sql('control')}")
    mismatch_counts = {
        clean(reason): int(count)
        for reason, count in connection.execute(
            "SELECT mismatch_reason, COUNT(*) FROM control_mismatches WHERE mismatch_reason IS NOT NULL GROUP BY 1 ORDER BY 1"
        ).fetchall()
    }
    baseline_overlap = int(
        connection.execute("SELECT COUNT(*) FROM control_mismatches WHERE structure_id IS NOT NULL").fetchone()[0]
    )
    mismatch_count = sum(mismatch_counts.values())

    mismatch_path = output_dir / "signalforge_all_structure_bulk_outcome_control_mismatches.csv"
    mismatch_rows = [
        dict(zip([d[0] for d in connection.description], row))
        for row in connection.execute(
            "SELECT * FROM control_mismatches WHERE mismatch_reason IS NOT NULL ORDER BY mismatch_reason, source_strategy_candidate_id LIMIT 500"
        ).fetchall()
    ]
    write_csv(mismatch_path, mismatch_rows)

    control_counts_rows = [
        {"data_state": clean(state), "row_count": int(count)}
        for state, count in connection.execute(
            "SELECT data_state, COUNT(*) FROM control_planning_outcomes GROUP BY 1 ORDER BY 1"
        ).fetchall()
    ]
    control_counts_path = output_dir / "signalforge_all_structure_bulk_outcome_control_state_counts.csv"
    write_csv(control_counts_path, control_counts_rows)

    print(f"[sample] benchmarking {SAMPLE_SIZE:,} non-control same-expiration alternatives", flush=True)
    sample_filter = (
        "structure_id IN (SELECT structure_id FROM ("
        "SELECT structure_id FROM structures_all WHERE NOT is_current_control "
        f"AND lifecycle_policy_id='{POLICY_ID}' ORDER BY hash(structure_id) LIMIT {SAMPLE_SIZE}))"
    )
    started = time.monotonic()
    build_scope_tables(connection, prefix="sample", structure_filter_sql=sample_filter)
    sample_seconds = time.monotonic() - started
    sample_total = int(connection.execute("SELECT COUNT(*) FROM sample_planning_outcomes").fetchone()[0])
    sample_complete = int(connection.execute("SELECT COUNT(*) FROM sample_planning_outcomes WHERE data_state='complete'").fetchone()[0])
    sample_rate = sample_total / sample_seconds if sample_seconds > 0 else None

    same_exp_total = int(
        connection.execute(
            f"SELECT COUNT(*) FROM structures_all WHERE lifecycle_policy_id='{POLICY_ID}'"
        ).fetchone()[0]
    )
    multi_exp_total = int(source_counts[0] - same_exp_total)
    estimated_seconds = same_exp_total / sample_rate if sample_rate and sample_rate > 0 else None
    conservative_seconds = estimated_seconds * 1.75 if estimated_seconds is not None else None

    sample_state_rows = [
        {"data_state": clean(state), "row_count": int(count)}
        for state, count in connection.execute(
            "SELECT data_state, COUNT(*) FROM sample_planning_outcomes GROUP BY 1 ORDER BY 1"
        ).fetchall()
    ]
    sample_counts_path = output_dir / "signalforge_all_structure_bulk_outcome_sample_state_counts.csv"
    write_csv(sample_counts_path, sample_state_rows)

    sample_path = output_dir / "signalforge_all_structure_bulk_outcome_sample_rows.csv"
    sample_rows = [
        dict(zip([d[0] for d in connection.description], row))
        for row in connection.execute(
            """
            SELECT structure_id, source_strategy_candidate_id, symbol, decision_date, strategy,
                   holding_period_days, target_exit_date, selected_exit_date, data_state,
                   net_executable_adjusted_return, net_pnl_per_contract_dollars,
                   executable_risk_capital_per_contract_dollars
              FROM sample_planning_outcomes
             ORDER BY structure_id
             LIMIT 500
            """
        ).fetchall()
    ]
    write_csv(sample_path, sample_rows)

    checks = {
        "source_structures_exact": int(source_counts[0]) == EXPECTED_STRUCTURES,
        "source_legs_exact": int(source_counts[1]) == EXPECTED_LEGS,
        "source_controls_exact": int(source_counts[2]) == EXPECTED_CONTROLS,
        "baseline_rows_positive": baseline_stats["row_count"] > 50_000,
        "baseline_rows_exact": baseline_stats["row_count"] == EXPECTED_BASELINE_ROWS,
        "baseline_complete_exact": baseline_stats["state_counts"].get("complete", 0) == EXPECTED_BASELINE_COMPLETE,
        "baseline_missing_common_date_exact": baseline_stats["state_counts"].get("partial_missing_target_through_forward_common_date", 0) == EXPECTED_BASELINE_MISSING_COMMON_DATE,
        "baseline_selected_date_partition_exact": baseline_stats["selected_exit_date_count"] + baseline_stats["missing_selected_exit_date_count"] == baseline_stats["row_count"],
        "baseline_legacy_payload_normalized_exact": baseline_stats["legacy_complete_payload_ignored_count"] == EXPECTED_BASELINE_MISSING_COMMON_DATE,
        "baseline_ids_present": baseline_stats["missing_id_count"] == 0,
        "baseline_ids_unique": baseline_stats["duplicate_id_count"] == 0,
        "baseline_overlap_exact": baseline_overlap == baseline_stats["row_count"],
        "bulk_control_parity_exact": mismatch_count == 0,
        "control_runtime_positive": control_seconds > 0,
        "sample_count_exact": sample_total == SAMPLE_SIZE,
        "sample_complete_positive": sample_complete > 0,
        "sample_rate_positive": bool(sample_rate and sample_rate > 0),
        "same_multi_partition_exact": same_exp_total + multi_exp_total == EXPECTED_STRUCTURES,
        "canonical_mutation_not_performed": True,
        "expectancy_not_trained": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]

    summary_path = output_dir / "signalforge_all_structure_bulk_outcome_parity_preflight_summary.json"
    summary = {
        "adapter_type": "all_structure_bulk_outcome_parity_preflight_builder",
        "artifact_type": "signalforge_all_structure_bulk_outcome_parity_preflight",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "source_counts": {
            "structure_row_count": int(source_counts[0]),
            "leg_row_count": int(source_counts[1]),
            "current_control_count": int(source_counts[2]),
            "same_expiration_structure_count": same_exp_total,
            "multi_expiration_contract_only_count": multi_exp_total,
        },
        "baseline": {
            **baseline_stats,
            "overlap_count": baseline_overlap,
            "mismatch_count": mismatch_count,
            "mismatch_reason_counts": mismatch_counts,
        },
        "control_bulk_engine": {
            "runtime_seconds": control_seconds,
            "structures_per_second": EXPECTED_CONTROLS / control_seconds if control_seconds > 0 else None,
            "state_counts": {row["data_state"]: row["row_count"] for row in control_counts_rows},
        },
        "alternative_sample": {
            "sample_size": sample_total,
            "complete_count": sample_complete,
            "completion_rate": sample_complete / sample_total if sample_total else None,
            "runtime_seconds": sample_seconds,
            "structures_per_second": sample_rate,
            "state_counts": {row["data_state"]: row["row_count"] for row in sample_state_rows},
            "estimated_full_same_expiration_runtime_seconds": estimated_seconds,
            "conservative_full_runtime_seconds": conservative_seconds,
        },
        "inputs": {
            "structure_summary_path": str(structure_summary_path),
            "structure_summary_sha256": sha256(structure_summary_path),
            "structure_cache_root": str(structure_cache),
            "continuity_summary_path": str(continuity_summary_path),
            "continuity_summary_sha256": sha256(continuity_summary_path),
            "quotes_valid_path": str(quotes_path),
            "quotes_valid_sha256": sha256(quotes_path),
            "clean_rebuild_summary_path": str(rebuild_summary_path),
            "clean_rebuild_summary_sha256": sha256(rebuild_summary_path),
            "clean_scheduled_rows_path": str(baseline_path),
            "clean_scheduled_rows_sha256": sha256(baseline_path),
        },
        "paths": {
            "database_path": str(db_path),
            "mismatches_path": str(mismatch_path),
            "control_state_counts_path": str(control_counts_path),
            "sample_state_counts_path": str(sample_counts_path),
            "sample_rows_path": str(sample_path),
            "summary_path": str(summary_path),
        },
        "policy_contract": {
            "lifecycle_policy_id": POLICY_ID,
            "entry_exit_fill_fraction": 0.25,
            "per_contract_leg_side_fee_dollars": 0.75,
            "minimum_per_leg_order_dollars": 1.0,
            "maximum_prior_days": 0,
            "maximum_forward_days": 10,
            "one_common_date_for_all_legs": True,
            "baseline_control_projection": "top_level_clean_rebuild_state_with_legacy_payload_ignored_for_excluded_rows",
        },
        "canonical_mutation_policy": "none",
        "outcome_materialization_performed": False,
        "expectancy_trained": False,
        "promotion_performed": False,
        "commit_performed": False,
        "recommended_next_action": (
            "materialize package-level outcomes for all same-expiration alternatives with partitioned Parquet and checkpoint/resume"
            if not blockers
            else "resolve bulk outcome parity preflight blockers before full materialization"
        ),
    }
    write_json(summary_path, summary)
    connection.close()
    return summary
