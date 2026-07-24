"""Build a package-level common-date scheduled-close dataset and reusable warehouse."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import sqlite3
import time
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from signalforge.engines.execution.historical_executable_outcome import (
    PLANNING_POLICY_ID,
    default_historical_fill_policies,
    evaluate_policy_set,
)
from signalforge.engines.execution.lifecycle_policy import default_lifecycle_policy_catalog
from signalforge.engines.execution.package_common_date_exit import (
    MAX_FORWARD_CALENDAR_DAYS,
    POLICY_ID,
    SCHEMA_VERSION as EXIT_ENGINE_SCHEMA_VERSION,
    is_same_expiration,
    normalize_expirations,
    parse_date,
    select_target_through_forward_common_date,
)

SCHEMA_VERSION = "signalforge_feature_native_package_common_date_rebuild.v1"
EXPECTED_INPUT_ROWS = 68262
EXPECTED_COMMON_DATE_ROWS = 999853


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def row_id(row: Mapping[str, Any]) -> str:
    for key in ("quote_outcome_id", "leg_selection_id", "source_leg_selection_id", "strategy_candidate_id"):
        value = clean(row.get(key))
        if value:
            return value
    return "|".join([
        clean(row.get("decision_date") or row.get("date"))[:10],
        clean(row.get("symbol")).upper(),
        clean(row.get("strategy") or row.get("strategy_name")),
        clean(row.get("holding_period_days")),
    ])


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"Expected JSON object at {path}:{line_number}")
            yield value


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fields: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        seen: set[str] = set()
        ordered: list[str] = []
        for row in rows:
            for key in row:
                if key not in seen:
                    seen.add(key)
                    ordered.append(key)
        fields = ordered
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def discover_exit_path_summary(repo_root: Path) -> Path:
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_existing_complete_exit_path_common_date_audit_summary.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        paths = summary.get("paths") or {}
        rows = Path(clean(paths.get("rows_path")))
        dates = Path(clean(paths.get("all_common_dates_path")))
        training = Path(clean((summary.get("inputs") or {}).get("training_rows_path")))
        if (
            int(summary.get("input_row_count") or 0) == EXPECTED_INPUT_ROWS
            and int(summary.get("all_common_quote_date_manifest_row_count") or 0) == EXPECTED_COMMON_DATE_ROWS
            and rows.is_file() and dates.is_file() and training.is_file()
        ):
            return path
    raise FileNotFoundError("No complete 68,262-row exit-path audit with full outputs was found.")


def discover_continuity_summary(repo_root: Path, exit_summary: Mapping[str, Any]) -> Path:
    direct = Path(clean((exit_summary.get("inputs") or {}).get("continuity_summary_path")))
    if direct.is_file():
        return direct
    candidates = sorted(
        repo_root.joinpath("artifacts").rglob("signalforge_option_contract_continuity_identity_retention_audit_summary.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            summary = read_json(path)
        except Exception:
            continue
        sqlite_path = Path(clean((summary.get("paths") or {}).get("sqlite_index_path")))
        if sqlite_path.is_file():
            return path
    raise FileNotFoundError("No contract-continuity summary/index was found.")


def _progress(label: str, count: int, total: int, started: float, every: int = 5000) -> None:
    if count == 0 or count % every != 0:
        return
    elapsed = max(time.monotonic() - started, 1e-9)
    rate = count / elapsed
    remaining = max(total - count, 0)
    eta = remaining / rate if rate > 0 else float("inf")
    print(f"[{label}] {count:,}/{total:,} ({count/total:.1%}) rate={rate:,.1f}/s eta={eta/60:.1f}m", flush=True)


def build_warehouse(
    *,
    warehouse_path: Path,
    audit_rows_path: Path,
    common_dates_path: Path,
    training_rows_path: Path,
) -> dict[str, Any]:
    temporary = warehouse_path.with_suffix(".building.sqlite")
    if temporary.exists():
        temporary.unlink()
    connection = sqlite3.connect(str(temporary))
    connection.executescript(
        """
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        PRAGMA temp_store=MEMORY;
        CREATE TABLE audit_rows (
            quote_outcome_id TEXT PRIMARY KEY,
            symbol TEXT,
            strategy TEXT,
            holding_period_days INTEGER,
            decision_date TEXT,
            target_exit_date TEXT,
            earliest_expiration TEXT,
            current_outcome_date TEXT,
            current_exit_classification TEXT,
            current_exit_leg_dates_json TEXT,
            package_forward_date TEXT,
            common_date_count INTEGER
        );
        CREATE TABLE common_dates (
            quote_outcome_id TEXT NOT NULL,
            common_quote_date TEXT NOT NULL,
            source_layer_id TEXT NOT NULL,
            source_layer_type TEXT,
            days_from_target INTEGER,
            target_relation TEXT,
            PRIMARY KEY (quote_outcome_id, common_quote_date)
        );
        CREATE TABLE structure_legs (
            quote_outcome_id TEXT NOT NULL,
            leg_index INTEGER NOT NULL,
            option_symbol TEXT,
            expiration TEXT,
            strike TEXT,
            option_right TEXT,
            action TEXT,
            quantity REAL,
            PRIMARY KEY (quote_outcome_id, leg_index)
        );
        """
    )
    started = time.monotonic()
    batch: list[tuple[Any, ...]] = []
    audit_count = 0
    for row in iter_jsonl(audit_rows_path):
        audit_count += 1
        batch.append((
            clean(row.get("quote_outcome_id")), clean(row.get("symbol")), clean(row.get("strategy")),
            int(number(row.get("holding_period_days")) or 0), clean(row.get("decision_date"))[:10],
            clean(row.get("target_exit_date"))[:10], clean(row.get("earliest_expiration"))[:10],
            clean(row.get("current_outcome_date"))[:10], clean(row.get("current_exit_classification")),
            json.dumps(row.get("current_exit_leg_dates") or []),
            clean(row.get("package_rule_target_forward_only_10_date"))[:10],
            int(number(row.get("all_common_quote_date_count")) or 0),
        ))
        if len(batch) >= 5000:
            connection.executemany("INSERT INTO audit_rows VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", batch)
            batch.clear()
            _progress("warehouse:audit", audit_count, EXPECTED_INPUT_ROWS, started)
    if batch:
        connection.executemany("INSERT INTO audit_rows VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", batch)

    batch.clear(); common_count = 0; started = time.monotonic()
    for row in iter_jsonl(common_dates_path):
        common_count += 1
        batch.append((
            clean(row.get("quote_outcome_id")), clean(row.get("common_quote_date"))[:10],
            clean(row.get("source_layer_id")), clean(row.get("source_layer_type")),
            int(number(row.get("days_from_target")) or 0), clean(row.get("target_relation")),
        ))
        if len(batch) >= 20000:
            connection.executemany("INSERT OR REPLACE INTO common_dates VALUES (?,?,?,?,?,?)", batch)
            batch.clear()
            _progress("warehouse:dates", common_count, EXPECTED_COMMON_DATE_ROWS, started, every=100000)
    if batch:
        connection.executemany("INSERT OR REPLACE INTO common_dates VALUES (?,?,?,?,?,?)", batch)

    batch.clear(); training_count = 0; started = time.monotonic()
    for row in iter_jsonl(training_rows_path):
        training_count += 1
        rid = row_id(row)
        legs = [dict(x) for x in row.get("selected_legs") or [] if isinstance(x, Mapping)]
        for index, leg in enumerate(legs, start=1):
            batch.append((rid, index, clean(leg.get("option_symbol")), clean(leg.get("expiration"))[:10],
                          clean(leg.get("strike")), clean(leg.get("option_right") or leg.get("right")),
                          clean(leg.get("action")), number(leg.get("quantity")) or 1.0))
        if len(batch) >= 10000:
            connection.executemany("INSERT OR REPLACE INTO structure_legs VALUES (?,?,?,?,?,?,?,?)", batch)
            batch.clear()
        _progress("warehouse:legs", training_count, EXPECTED_INPUT_ROWS, started)
    if batch:
        connection.executemany("INSERT OR REPLACE INTO structure_legs VALUES (?,?,?,?,?,?,?,?)", batch)

    connection.executescript(
        """
        CREATE INDEX idx_common_dates_date ON common_dates(common_quote_date, source_layer_id);
        CREATE INDEX idx_common_dates_entry ON common_dates(quote_outcome_id, days_from_target);
        CREATE INDEX idx_structure_legs_symbol ON structure_legs(option_symbol, expiration);
        CREATE VIEW fast_current_exit_validation AS
        SELECT a.quote_outcome_id,
               a.current_exit_classification,
               a.current_outcome_date,
               CASE WHEN c.quote_outcome_id IS NOT NULL THEN 1 ELSE 0 END AS current_date_is_common,
               a.package_forward_date
          FROM audit_rows a
          LEFT JOIN common_dates c
            ON c.quote_outcome_id = a.quote_outcome_id
           AND c.common_quote_date = a.current_outcome_date;
        """
    )
    connection.commit()
    connection.execute("PRAGMA optimize")
    connection.close()
    if warehouse_path.exists():
        warehouse_path.unlink()
    temporary.replace(warehouse_path)
    return {
        "audit_row_count": audit_count,
        "common_date_row_count": common_count,
        "training_row_count": training_count,
        "warehouse_path": str(warehouse_path),
        "warehouse_sha256": sha256(warehouse_path),
        "warehouse_bytes": warehouse_path.stat().st_size,
    }


def _query_quote(
    connection: sqlite3.Connection,
    *,
    layer_id: str,
    quote_date: str,
    option_symbol: str,
    contract_key: str,
) -> dict[str, Any] | None:
    symbol_norm = "".join(clean(option_symbol).upper().split())
    row = connection.execute(
        """
        SELECT layer_id, layer_type, source_path, option_symbol_norm, contract_key,
               quote_date, bid, ask, mid, volume, open_interest, delta
          FROM quotes
         WHERE layer_id = ? AND quote_date = ? AND quote_complete = 1
           AND bid IS NOT NULL AND ask IS NOT NULL AND mid IS NOT NULL
           AND bid >= 0 AND ask >= bid AND mid >= bid AND mid <= ask
           AND (option_symbol_norm = ? OR contract_key = ?)
         ORDER BY CASE WHEN option_symbol_norm = ? THEN 0 ELSE 1 END
         LIMIT 1
        """,
        (layer_id, quote_date, symbol_norm, contract_key, symbol_norm),
    ).fetchone()
    if row is None:
        return None
    fields = ("layer_id","layer_type","source_path","option_symbol_norm","contract_key","quote_date","bid","ask","mid","volume","open_interest","delta")
    return dict(zip(fields, row))


def _normalize_right(value: Any) -> str:
    text = clean(value).lower()
    if text in {"c", "call", "optionright.call", "0"} or text.endswith(".call"):
        return "call"
    if text in {"p", "put", "optionright.put", "1"} or text.endswith(".put"):
        return "put"
    return text


def _normalize_strike(value: Any) -> str:
    parsed = number(value)
    if parsed is None:
        return clean(value)
    return f"{parsed:.8f}".rstrip("0").rstrip(".") or "0"


def _contract_key(symbol: Any, expiration: Any, strike: Any, right: Any) -> str:
    return "|".join([clean(symbol).upper(), clean(expiration)[:10], _normalize_strike(strike), _normalize_right(right)])


def _exit_legs(
    *,
    row: Mapping[str, Any],
    quote_date: str,
    source_layer_id: str,
    quote_connection: sqlite3.Connection,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    selected = [dict(x) for x in row.get("selected_legs") or [] if isinstance(x, Mapping)]
    symbol = clean(row.get("symbol") or row.get("underlying_symbol")).upper()
    result: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    for index, leg in enumerate(selected, start=1):
        key = _contract_key(symbol, leg.get("expiration"), leg.get("strike"), leg.get("option_right") or leg.get("right"))
        quote = _query_quote(
            quote_connection,
            layer_id=source_layer_id,
            quote_date=quote_date,
            option_symbol=clean(leg.get("option_symbol")),
            contract_key=key,
        )
        if quote is None:
            return [], provenance
        exit_leg = dict(leg)
        exp = parse_date(leg.get("expiration")); qd = parse_date(quote_date)
        exit_leg.update({
            "exit_quote_date": quote_date,
            "exit_bid": number(quote.get("bid")), "exit_ask": number(quote.get("ask")),
            "exit_mid_price": number(quote.get("mid")), "exit_delta": number(quote.get("delta")),
            "exit_volume": number(quote.get("volume")), "exit_open_interest": number(quote.get("open_interest")),
            "exit_dte": (exp - qd).days if exp and qd else None,
            "exit_quote_source_layer_id": quote.get("layer_id"),
            "exit_quote_source_path": quote.get("source_path"),
            "exit_quote_source_contract_key": quote.get("contract_key"),
        })
        result.append(exit_leg)
        provenance.append({
            "leg_index": index, "option_symbol": leg.get("option_symbol"), "contract_key": key,
            "quote_date": quote_date, "source_layer_id": quote.get("layer_id"),
            "source_layer_type": quote.get("layer_type"), "source_path": quote.get("source_path"),
            "bid": quote.get("bid"), "ask": quote.get("ask"), "mid": quote.get("mid"),
        })
    return result, provenance


def _apply_outcome(
    *, row: Mapping[str, Any], quote_date: str, source_layer_id: str,
    exit_legs: Sequence[Mapping[str, Any]], provenance: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    policies = default_historical_fill_policies()
    outcomes = evaluate_policy_set(row=row, exit_legs=exit_legs, policies=policies)
    training = outcomes[PLANNING_POLICY_ID]
    output = dict(row)
    output.update({
        "adapter_type": "feature_native_package_common_date_rebuild_builder",
        "schema_version": SCHEMA_VERSION,
        "package_common_date_exit_engine_schema_version": EXIT_ENGINE_SCHEMA_VERSION,
        "lifecycle_policy_id": POLICY_ID,
        "lifecycle_policy_kind": "scheduled_close_common_date",
        "lifecycle_quote_date_rule": "target_through_bounded_forward_common_date",
        "lifecycle_max_prior_calendar_days": 0,
        "lifecycle_max_forward_calendar_days": MAX_FORWARD_CALENDAR_DAYS,
        "package_common_date_rebuild_applied": True,
        "outcome_date": quote_date,
        "outcome_availability_date": quote_date,
        "exit_legs": [dict(x) for x in exit_legs],
        "package_common_date_source_layer_id": source_layer_id,
        "package_common_date_provenance": [dict(x) for x in provenance],
        "execution_policy_outcomes": {
            policy_id: {k: v for k, v in result.items() if k != "fill_observations"}
            for policy_id, result in outcomes.items()
        },
        "training_execution_policy_id": PLANNING_POLICY_ID,
        "data_state": training.get("data_state"),
        "outcome_state": training.get("outcome_state"),
    })
    if clean(training.get("data_state")) == "complete":
        output.update({
            "entry_net_executable_debit": training.get("entry_net_executable_debit"),
            "exit_strategy_executable_value": training.get("exit_strategy_executable_value"),
            "strategy_pnl": training.get("net_pnl_per_contract_points"),
            "strategy_net_pnl_per_contract_dollars": training.get("net_pnl_per_contract_dollars"),
            "risk_capital": (number(training.get("executable_risk_capital_per_contract_dollars")) or 0.0) / 100.0,
            "strategy_adjusted_return": training.get("net_executable_adjusted_return"),
            "strategy_return": training.get("net_executable_adjusted_return"),
            "gross_midpoint_adjusted_return": training.get("gross_midpoint_adjusted_return"),
            "round_trip_fees_per_contract_dollars": training.get("round_trip_fees_per_contract_dollars"),
            "entry_fill_concession_per_contract_dollars": training.get("entry_fill_concession_per_contract_dollars"),
            "exit_fill_concession_per_contract_dollars": training.get("exit_fill_concession_per_contract_dollars"),
            "maximum_relative_spread": training.get("maximum_relative_spread"),
            "outcome_valuation_owner": "signalforge.engines.execution.historical_executable_outcome",
        })
    return output, training


def _profit_factor(rows: Sequence[Mapping[str, Any]], value_key: str) -> float | None:
    gains = sum(max(number(row.get(value_key)) or 0.0, 0.0) for row in rows)
    losses = -sum(min(number(row.get(value_key)) or 0.0, 0.0) for row in rows)
    if losses <= 0:
        return None
    return gains / losses


def build_package_common_date_rebuild(*, repo_root: Path, output_dir: Path) -> dict[str, Any]:
    repo_root = repo_root.resolve(); output_dir = output_dir.resolve(); output_dir.mkdir(parents=True, exist_ok=True)
    exit_summary_path = discover_exit_path_summary(repo_root)
    exit_summary = read_json(exit_summary_path)
    paths = exit_summary["paths"]; inputs = exit_summary["inputs"]
    audit_rows_path = Path(clean(paths["rows_path"])); common_dates_path = Path(clean(paths["all_common_dates_path"]))
    training_rows_path = Path(clean(inputs["training_rows_path"]))
    continuity_summary_path = discover_continuity_summary(repo_root, exit_summary)
    continuity_summary = read_json(continuity_summary_path)
    continuity_index_path = Path(clean(continuity_summary["paths"]["sqlite_index_path"]))

    catalog = {c.policy_id: c for c in default_lifecycle_policy_catalog()}
    contract = catalog[POLICY_ID]
    contract_errors = contract.validate()
    if contract_errors or contract.max_prior_calendar_days != 0 or contract.max_forward_calendar_days != 10:
        raise RuntimeError(f"Scheduled-close lifecycle contract mismatch: {contract_errors}")

    warehouse_path = output_dir / "signalforge_common_date_continuity_warehouse.sqlite"
    warehouse_stats = build_warehouse(
        warehouse_path=warehouse_path, audit_rows_path=audit_rows_path,
        common_dates_path=common_dates_path, training_rows_path=training_rows_path,
    )

    scheduled_rows_path = output_dir / "signalforge_scheduled_close_common_date_outcome_rows.jsonl"
    training_outcomes_path = output_dir / "signalforge_scheduled_close_common_date_training_eligible_rows.jsonl"
    excluded_path = output_dir / "signalforge_scheduled_close_common_date_training_excluded_rows.jsonl"
    multi_exp_path = output_dir / "signalforge_multi_expiration_contract_only_rows.jsonl"
    comparison_path = output_dir / "signalforge_scheduled_close_common_date_old_new_comparison.jsonl"
    scope_path = output_dir / "signalforge_scheduled_close_common_date_by_strategy_horizon.csv"
    category_path = output_dir / "signalforge_scheduled_close_common_date_category_counts.csv"
    sample_path = output_dir / "signalforge_scheduled_close_common_date_rebuild_sample.jsonl"
    summary_path = output_dir / "signalforge_scheduled_close_common_date_rebuild_summary.json"

    wh = sqlite3.connect(str(warehouse_path)); wh.row_factory = sqlite3.Row
    quotes = sqlite3.connect(str(continuity_index_path)); quotes.execute("PRAGMA query_only=ON")
    counts: Counter[str] = Counter(); scope: dict[tuple[str, int], Counter[str]] = defaultdict(Counter)
    seen: set[str] = set(); duplicate_count = 0; old_after_expiration = 0; new_temporal_violations = 0
    comparison_rows_by_scope: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    sample: list[dict[str, Any]] = []
    started = time.monotonic()

    with (scheduled_rows_path.open("w",encoding="utf-8",newline="\n") as allh,
          training_outcomes_path.open("w",encoding="utf-8",newline="\n") as trainh,
          excluded_path.open("w",encoding="utf-8",newline="\n") as exclh,
          multi_exp_path.open("w",encoding="utf-8",newline="\n") as multih,
          comparison_path.open("w",encoding="utf-8",newline="\n") as comph):
        for index, row in enumerate(iter_jsonl(training_rows_path), start=1):
            rid = row_id(row)
            if rid in seen: duplicate_count += 1
            seen.add(rid)
            strategy = clean(row.get("strategy") or row.get("strategy_name")); horizon = int(number(row.get("holding_period_days")) or 0)
            key = (strategy, horizon); scope[key]["input_rows"] += 1; counts["input_rows"] += 1
            selected = [dict(x) for x in row.get("selected_legs") or [] if isinstance(x, Mapping)]
            expirations = normalize_expirations(selected)
            audit = wh.execute("SELECT * FROM audit_rows WHERE quote_outcome_id=?", (rid,)).fetchone()
            if audit is None:
                category = "audit_row_missing"
                out = dict(row); out.update({"lifecycle_policy_id": POLICY_ID,"data_state":"partial_audit_row_missing","outcome_state":"partial_audit_row_missing","exclusion_reason":category})
                exclh.write(json.dumps(out,sort_keys=True,default=str)+"\n"); counts[category]+=1; scope[key][category]+=1
                continue
            earliest_exp = clean(audit["earliest_expiration"])
            for d in json.loads(audit["current_exit_leg_dates_json"] or "[]"):
                pd=parse_date(d); pe=parse_date(earliest_exp)
                old_after_expiration += int(bool(pd and pe and pd > pe))

            if not is_same_expiration(selected):
                category = "multi_expiration_contract_only"
                out = dict(row); out.update({
                    "lifecycle_policy_id": "contract_only_pending_multi_expiration_state_machine",
                    "data_state": "partial_unmodeled_multi_expiration_lifecycle",
                    "outcome_state": "partial_unmodeled_multi_expiration_lifecycle",
                    "exclusion_reason": category,
                    "selected_expirations": list(expirations),
                })
                multih.write(json.dumps(out,sort_keys=True,default=str)+"\n")
                counts[category]+=1; scope[key][category]+=1
                continue

            date_rows = [dict(x) for x in wh.execute(
                "SELECT common_quote_date, source_layer_id, days_from_target FROM common_dates WHERE quote_outcome_id=? ORDER BY days_from_target, source_layer_id",
                (rid,),
            )]
            selection = select_target_through_forward_common_date(
                date_rows, target_date=clean(audit["target_exit_date"]), earliest_expiration=earliest_exp,
                maximum_forward_days=MAX_FORWARD_CALENDAR_DAYS,
            )
            if selection is None:
                category = "missing_target_through_forward_common_date"
                out = dict(row); out.update({
                    "lifecycle_policy_id": POLICY_ID,
                    "lifecycle_quote_date_rule": "target_through_bounded_forward_common_date",
                    "data_state": "partial_missing_target_through_forward_common_date",
                    "outcome_state": "partial_missing_target_through_forward_common_date",
                    "exclusion_reason": category,
                    "package_common_date_count": len(date_rows),
                })
                allh.write(json.dumps(out,sort_keys=True,default=str)+"\n"); exclh.write(json.dumps(out,sort_keys=True,default=str)+"\n")
                counts[category]+=1; counts["scheduled_same_expiration_rows"]+=1; scope[key][category]+=1
                continue

            legs, provenance = _exit_legs(row=row, quote_date=selection.quote_date,
                source_layer_id=selection.source_layer_id, quote_connection=quotes)
            if len(legs) != len(selected):
                category = "common_date_quote_lookup_incomplete"
                out = dict(row); out.update({
                    "lifecycle_policy_id": POLICY_ID,"data_state":"partial_common_date_quote_lookup_incomplete",
                    "outcome_state":"partial_common_date_quote_lookup_incomplete","exclusion_reason":category,
                    "selected_package_quote_date":selection.quote_date,"selected_source_layer_id":selection.source_layer_id,
                })
                allh.write(json.dumps(out,sort_keys=True,default=str)+"\n"); exclh.write(json.dumps(out,sort_keys=True,default=str)+"\n")
                counts[category]+=1; counts["scheduled_same_expiration_rows"]+=1; scope[key][category]+=1
                continue

            rebuilt, training = _apply_outcome(row=row, quote_date=selection.quote_date,
                source_layer_id=selection.source_layer_id, exit_legs=legs, provenance=provenance)
            rebuilt["package_days_from_target"] = selection.days_from_target
            rebuilt["package_target_exact"] = selection.target_exact
            rebuilt["prior_date_substitution_used"] = False
            counts["scheduled_same_expiration_rows"] += 1
            allh.write(json.dumps(rebuilt,sort_keys=True,default=str)+"\n")
            old_return=number(row.get("strategy_adjusted_return")); new_return=number(rebuilt.get("strategy_adjusted_return"))
            old_date=clean(row.get("outcome_date"))[:10]; old_leg_dates=sorted({clean(x.get("exit_quote_date"))[:10] for x in row.get("exit_legs") or [] if isinstance(x,Mapping) and clean(x.get("exit_quote_date"))})
            comparison={
                "quote_outcome_id":rid,"symbol":clean(row.get("symbol")).upper(),"strategy":strategy,"holding_period_days":horizon,
                "old_outcome_date":old_date,"old_exit_leg_dates":old_leg_dates,"old_was_asynchronous":len(old_leg_dates)>1,
                "new_outcome_date":selection.quote_date,"new_source_layer_id":selection.source_layer_id,
                "date_changed":old_date != selection.quote_date or len(old_leg_dates)>1,
                "old_adjusted_return":old_return,"new_adjusted_return":new_return,
                "adjusted_return_change":(new_return-old_return) if old_return is not None and new_return is not None else None,
                "new_data_state":clean(training.get("data_state")),"package_days_from_target":selection.days_from_target,
            }
            comph.write(json.dumps(comparison,sort_keys=True,default=str)+"\n"); comparison_rows_by_scope[key].append(comparison)
            if clean(training.get("data_state")) == "complete":
                trainh.write(json.dumps(rebuilt,sort_keys=True,default=str)+"\n"); counts["training_eligible_rows"]+=1; scope[key]["training_eligible_rows"]+=1
                if (new_return or 0.0) < 0: counts["negative_training_rows"]+=1
                elif (new_return or 0.0) > 0: counts["positive_training_rows"]+=1
                else: counts["zero_training_rows"]+=1
            else:
                category = f"technical_outcome_exclusion:{clean(training.get('data_state')) or 'unknown'}"
                rebuilt["exclusion_reason"] = category
                exclh.write(json.dumps(rebuilt,sort_keys=True,default=str)+"\n"); counts[category]+=1; scope[key][category]+=1
            qd=parse_date(selection.quote_date); target=parse_date(audit["target_exit_date"]); exp=parse_date(earliest_exp)
            if not (qd and target and exp and target <= qd <= exp and (qd-target).days <= 10): new_temporal_violations += 1
            if len(sample)<150 and (comparison["old_was_asynchronous"] or comparison["date_changed"] or clean(training.get("data_state"))!="complete"):
                sample.append(comparison)
            _progress("rebuild", index, EXPECTED_INPUT_ROWS, started)

    wh.close(); quotes.close()
    with sample_path.open("w",encoding="utf-8",newline="\n") as h:
        for row in sample: h.write(json.dumps(row,sort_keys=True,default=str)+"\n")

    scope_rows=[]
    for key,c in sorted(scope.items()):
        comps=comparison_rows_by_scope.get(key,[])
        old_vals=[number(x.get("old_adjusted_return")) for x in comps]; old_vals=[x for x in old_vals if x is not None]
        new_vals=[number(x.get("new_adjusted_return")) for x in comps]; new_vals=[x for x in new_vals if x is not None]
        scope_rows.append({
            "strategy":key[0],"holding_period_days":key[1],"input_rows":c["input_rows"],
            "multi_expiration_contract_only":c["multi_expiration_contract_only"],
            "training_eligible_rows":c["training_eligible_rows"],
            "training_coverage":c["training_eligible_rows"]/c["input_rows"] if c["input_rows"] else 0.0,
            "missing_target_through_forward_common_date":c["missing_target_through_forward_common_date"],
            "date_changed_count":sum(bool(x.get("date_changed")) for x in comps),
            "asynchronous_old_count":sum(bool(x.get("old_was_asynchronous")) for x in comps),
            "old_average_adjusted_return":sum(old_vals)/len(old_vals) if old_vals else None,
            "new_average_adjusted_return":sum(new_vals)/len(new_vals) if new_vals else None,
            "old_profit_factor":_profit_factor(comps,"old_adjusted_return"),
            "new_profit_factor":_profit_factor(comps,"new_adjusted_return"),
        })
    write_csv(scope_path,scope_rows)
    category_rows=[{"category":k,"row_count":v} for k,v in sorted(counts.items())]
    write_csv(category_path,category_rows)

    checks={
        "input_rows_68262":counts["input_rows"]==EXPECTED_INPUT_ROWS,
        "unique_input_ids":len(seen)==counts["input_rows"] and duplicate_count==0,
        "warehouse_audit_rows_68262":warehouse_stats["audit_row_count"]==EXPECTED_INPUT_ROWS,
        "warehouse_common_dates_999853":warehouse_stats["common_date_row_count"]==EXPECTED_COMMON_DATE_ROWS,
        "partition_input":counts["scheduled_same_expiration_rows"]+counts["multi_expiration_contract_only"]==EXPECTED_INPUT_ROWS,
        "multi_expiration_not_training_eligible":all(r["training_eligible_rows"]==0 for r in scope_rows if r["strategy"] in {"calendar_spread","diagonal_spread"}),
        "new_temporal_violations_zero":new_temporal_violations==0,
        "negative_outcomes_retained":counts["negative_training_rows"]>0,
        "scheduled_contract_valid":not contract_errors and contract.max_prior_calendar_days==0 and contract.max_forward_calendar_days==10,
        "canonical_mutation_not_performed":True,
    }
    blockers=[k for k,v in checks.items() if not v]
    summary={
        "adapter_type":"feature_native_package_common_date_rebuild_builder",
        "artifact_type":"signalforge_scheduled_close_common_date_rebuild",
        "contract":"scheduled_close_common_date_rebuild",
        "schema_version":SCHEMA_VERSION,
        "is_ready":not blockers,"blocker_count":len(blockers),"blockers":blockers,"checks":checks,
        "input_row_count":counts["input_rows"],"unique_input_id_count":len(seen),"duplicate_input_id_count":duplicate_count,
        "lifecycle_policy":contract.to_dict(),
        "category_counts":dict(sorted(counts.items())),
        "old_current_exit_dates_after_expiration_count":old_after_expiration,
        "new_temporal_violation_count":new_temporal_violations,
        "warehouse":warehouse_stats,
        "inputs":{
            "exit_path_summary_path":str(exit_summary_path),"exit_path_summary_sha256":sha256(exit_summary_path),
            "audit_rows_path":str(audit_rows_path),"audit_rows_sha256":sha256(audit_rows_path),
            "common_dates_path":str(common_dates_path),"common_dates_sha256":sha256(common_dates_path),
            "training_rows_path":str(training_rows_path),"training_rows_sha256":sha256(training_rows_path),
            "continuity_index_path":str(continuity_index_path),"continuity_index_sha256":sha256(continuity_index_path),
        },
        "paths":{
            "scheduled_rows_path":str(scheduled_rows_path),"training_rows_path":str(training_outcomes_path),
            "excluded_rows_path":str(excluded_path),"multi_expiration_rows_path":str(multi_exp_path),
            "comparison_rows_path":str(comparison_path),"strategy_horizon_path":str(scope_path),
            "category_counts_path":str(category_path),"sample_path":str(sample_path),"warehouse_path":str(warehouse_path),
            "summary_path":str(summary_path),
        },
        "canonical_mutation_policy":"none","promotion_performed":False,"commit_performed":False,
        "recommended_next_action":"review package-level rebuild economics and training coverage, then run policy-aware net walk-forward expectancy only on the rebuilt training rows",
    }
    write_json(summary_path,summary)
    return summary
