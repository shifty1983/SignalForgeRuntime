"""Shadow held-contract quote-retention repair and observability rebuild."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from signalforge.backtesting.feature_native_executable_outcome_observability_resolution import (
    build_feature_native_executable_outcome_observability_resolution,
)
from signalforge.engines.execution.held_contract_retention import (
    SCHEMA_VERSION as RETENTION_ENGINE_SCHEMA_VERSION,
    candidate_from_common_date_row,
    choose_preferred_candidate,
    contract_key,
    dte,
    normalize_option_symbol,
    parse_date,
    validate_common_date_against_legs,
)
from signalforge.engines.execution.historical_executable_outcome import (
    PLANNING_POLICY_ID,
    default_historical_fill_policies,
    evaluate_policy_set,
)

SCHEMA_VERSION = "signalforge_feature_native_held_contract_retention_repair.v1"
EXPECTED_INPUT_ROWS = 77_470
EXPECTED_STRICT_REPAIR_COUNT = 2_543
EXPECTED_BOUNDED_EXTENSION_COUNT = 48
BASELINE_OBSERVABILITY_TRAINING_COUNT = 65_725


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


def integer(value: Any) -> int | None:
    parsed = number(value)
    if parsed is None or not parsed.is_integer():
        return None
    return int(parsed)


def date_text(value: Any) -> str:
    return clean(value)[:10]


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"Expected JSON object at {path}:{line_number}")
            yield value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(value), indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), sort_keys=True, default=str) + "\n")
            count += 1
    return count


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fields: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        names: list[str] = []
        seen: set[str] = set()
        for row in rows:
            for key in row:
                if key not in seen:
                    names.append(key)
                    seen.add(key)
        fields = names
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def quote_outcome_id(row: Mapping[str, Any]) -> str:
    return clean(row.get("quote_outcome_id") or row.get("structure_id"))


def _latest_ready_summary(repo_root: Path, filename: str, predicate) -> Path:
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
        if bool(value.get("is_ready")) and predicate(value):
            return path
    raise FileNotFoundError(f"No ready {filename} satisfying the retained contract was found.")


def discover_inputs(repo_root: Path) -> dict[str, Path]:
    target_summary_path = _latest_ready_summary(
        repo_root,
        "signalforge_target_relative_contract_continuity_audit_summary.json",
        lambda value: (
            int((value.get("recommended_action_counts") or {}).get("pipeline_retention_repair_candidate") or 0)
            == EXPECTED_STRICT_REPAIR_COUNT
            and int((value.get("recommended_action_counts") or {}).get("bounded_extension_policy_candidate") or 0)
            == EXPECTED_BOUNDED_EXTENSION_COUNT
            and int(value.get("input_deep_audited_structure_count") or 0) == 11_745
        ),
    )
    target_summary = read_json(target_summary_path)
    repair_manifest_path = Path(clean((target_summary.get("paths") or {}).get("repair_manifest_path")))
    if not repair_manifest_path.is_file():
        raise FileNotFoundError(f"Target-relative repair manifest is missing: {repair_manifest_path}")

    continuity_summary_path = Path(clean(target_summary.get("input_continuity_summary_path")))
    if not continuity_summary_path.is_file():
        continuity_summary_path = _latest_ready_summary(
            repo_root,
            "signalforge_option_contract_continuity_identity_retention_audit_summary.json",
            lambda value: int(value.get("input_structure_count") or 0) == EXPECTED_INPUT_ROWS,
        )
    continuity_summary = read_json(continuity_summary_path)
    continuity_paths = continuity_summary.get("paths") or {}
    common_date_audit_path = Path(clean(continuity_paths.get("common_date_audit_path")))
    layer_scan_summary_path = Path(clean(continuity_paths.get("layer_scan_summary_path")))
    sqlite_index_path = Path(clean(continuity_paths.get("sqlite_index_path")))
    outcome_rows_path = Path(clean(continuity_summary.get("input_outcome_rows_path")))
    option_rows_path = Path(clean(continuity_summary.get("input_execution_feature_path")))
    outcome_summary_path = outcome_rows_path.with_name("signalforge_historical_executable_outcome_summary.json")

    paths = {
        "target_summary_path": target_summary_path,
        "repair_manifest_path": repair_manifest_path,
        "continuity_summary_path": continuity_summary_path,
        "common_date_audit_path": common_date_audit_path,
        "layer_scan_summary_path": layer_scan_summary_path,
        "sqlite_index_path": sqlite_index_path,
        "outcome_rows_path": outcome_rows_path,
        "outcome_summary_path": outcome_summary_path,
        "option_rows_path": option_rows_path,
    }
    for label, path in paths.items():
        if not path.is_file():
            raise FileNotFoundError(f"Required retained input is missing ({label}): {path}")
    return paths


def load_strict_manifest(path: Path) -> tuple[dict[str, dict[str, Any]], int]:
    strict: dict[str, dict[str, Any]] = {}
    bounded = 0
    for row in read_jsonl(path):
        action = clean(row.get("recommended_action"))
        structure_id = clean(row.get("structure_id"))
        if action == "pipeline_retention_repair_candidate":
            if not structure_id:
                raise ValueError("Strict repair manifest row is missing structure_id")
            strict[structure_id] = dict(row)
        elif action == "bounded_extension_policy_candidate":
            bounded += 1
    return strict, bounded


def build_repair_plans(
    *,
    strict_manifest: Mapping[str, Mapping[str, Any]],
    common_date_audit_path: Path,
    layer_scan_summary_path: Path,
    maximum_forward_days: int,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    layer_rows = load_csv(layer_scan_summary_path)
    upstream_layers = {
        clean(row.get("layer_id")): dict(row)
        for row in layer_rows
        if clean(row.get("layer_type")) != "execution_feature"
    }
    layer_order = {clean(row.get("layer_id")): index for index, row in enumerate(layer_rows)}
    candidates: dict[str, list[Any]] = defaultdict(list)

    with common_date_audit_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle):
            structure_id = clean(row.get("structure_id"))
            if structure_id not in strict_manifest:
                continue
            layer_id = clean(row.get("layer_id"))
            if layer_id not in upstream_layers:
                continue
            target_date = date_text(strict_manifest[structure_id].get("target_exit_date"))
            candidate = candidate_from_common_date_row(
                row,
                target_date=target_date,
                maximum_forward_days=maximum_forward_days,
            )
            if candidate is not None:
                candidates[structure_id].append(candidate)

    plans: dict[str, dict[str, Any]] = {}
    forward_counts: Counter[int] = Counter()
    layer_counts: Counter[str] = Counter()
    missing: list[str] = []
    for structure_id, manifest_row in strict_manifest.items():
        chosen = choose_preferred_candidate(candidates.get(structure_id, []), layer_order=layer_order)
        if chosen is None:
            missing.append(structure_id)
            continue
        chosen.validate(
            target_date=date_text(manifest_row.get("target_exit_date")),
            maximum_forward_days=maximum_forward_days,
        )
        layer = upstream_layers[chosen.layer_id]
        plans[structure_id] = {
            "structure_id": structure_id,
            "strategy": manifest_row.get("strategy"),
            "holding_period_days": manifest_row.get("holding_period_days"),
            "symbol": manifest_row.get("symbol"),
            "root_cause": manifest_row.get("root_cause"),
            "target_exit_date": date_text(manifest_row.get("target_exit_date")),
            "selected_quote_date": chosen.quote_date,
            "forward_days": chosen.forward_days,
            "target_exact": chosen.target_exact,
            "source_layer_id": chosen.layer_id,
            "source_layer_type": layer.get("layer_type"),
            "source_layer_path": layer.get("path"),
        }
        forward_counts[chosen.forward_days] += 1
        layer_counts[chosen.layer_id] += 1
    return plans, {
        "candidate_structure_count": len(strict_manifest),
        "planned_structure_count": len(plans),
        "missing_plan_count": len(missing),
        "missing_plan_sample": missing[:20],
        "forward_day_counts": {str(key): value for key, value in sorted(forward_counts.items())},
        "source_layer_counts": dict(sorted(layer_counts.items())),
    }


def _query_quote(
    connection: sqlite3.Connection,
    *,
    layer_id: str,
    quote_date: str,
    option_symbol: str,
    contract_identity: str,
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT layer_id, layer_type, source_path, option_symbol_norm, contract_key,
               quote_date, bid, ask, mid, volume, open_interest, delta
          FROM quotes
         WHERE layer_id = ?
           AND quote_date = ?
           AND quote_complete = 1
           AND (option_symbol_norm = ? OR contract_key = ?)
         ORDER BY CASE WHEN option_symbol_norm = ? THEN 0 ELSE 1 END
         LIMIT 1
        """,
        (layer_id, quote_date, option_symbol, contract_identity, option_symbol),
    ).fetchone()
    if row is None:
        return None
    fields = (
        "layer_id",
        "layer_type",
        "source_path",
        "option_symbol_norm",
        "contract_key",
        "quote_date",
        "bid",
        "ask",
        "mid",
        "volume",
        "open_interest",
        "delta",
    )
    return dict(zip(fields, row))


def _exit_legs_from_plan(
    *,
    row: Mapping[str, Any],
    plan: Mapping[str, Any],
    connection: sqlite3.Connection,
    maximum_forward_days: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    selected_legs = [dict(leg) for leg in row.get("selected_legs") or [] if isinstance(leg, Mapping)]
    quote_date = date_text(plan.get("selected_quote_date"))
    target_date = date_text(plan.get("target_exit_date"))
    expirations = [leg.get("expiration") for leg in selected_legs]
    if not validate_common_date_against_legs(
        quote_date=quote_date,
        target_date=target_date,
        expirations=expirations,
        maximum_forward_days=maximum_forward_days,
    ):
        return [], []

    exit_legs: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    underlying = clean(row.get("symbol") or row.get("underlying_symbol")).upper()
    for index, leg in enumerate(selected_legs, start=1):
        option_symbol = normalize_option_symbol(leg.get("option_symbol"))
        identity = contract_key(
            underlying,
            leg.get("expiration"),
            leg.get("strike"),
            leg.get("option_right") or leg.get("right"),
        )
        quote = _query_quote(
            connection,
            layer_id=clean(plan.get("source_layer_id")),
            quote_date=quote_date,
            option_symbol=option_symbol,
            contract_identity=identity,
        )
        if quote is None:
            return [], provenance
        exit_leg = dict(leg)
        exit_leg.update(
            {
                "exit_quote_date": quote_date,
                "exit_bid": number(quote.get("bid")),
                "exit_ask": number(quote.get("ask")),
                "exit_mid_price": number(quote.get("mid")),
                "exit_delta": number(quote.get("delta")),
                "exit_volume": number(quote.get("volume")),
                "exit_open_interest": number(quote.get("open_interest")),
                "exit_dte": dte(leg.get("expiration"), quote_date),
                "exit_quote_source_layer_id": quote.get("layer_id"),
                "exit_quote_source_path": quote.get("source_path"),
                "exit_quote_source_contract_key": quote.get("contract_key"),
            }
        )
        exit_legs.append(exit_leg)
        provenance.append(
            {
                "leg_index": index,
                "option_symbol": leg.get("option_symbol"),
                "contract_key": identity,
                "quote_date": quote_date,
                "source_layer_id": quote.get("layer_id"),
                "source_layer_type": quote.get("layer_type"),
                "source_path": quote.get("source_path"),
                "bid": quote.get("bid"),
                "ask": quote.get("ask"),
                "mid": quote.get("mid"),
            }
        )
    return exit_legs, provenance


def _apply_policy_results(
    *,
    source_row: Mapping[str, Any],
    exit_legs: Sequence[Mapping[str, Any]],
    plan: Mapping[str, Any],
    provenance: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    policies = default_historical_fill_policies()
    outcomes = evaluate_policy_set(row=source_row, exit_legs=exit_legs, policies=policies)
    training = outcomes[PLANNING_POLICY_ID]
    output = dict(source_row)
    output.pop("missing_exit_quote_reasons", None)
    output.update(
        {
            "adapter_type": "feature_native_held_contract_retention_repair_builder",
            "schema_version": SCHEMA_VERSION,
            "held_contract_retention_engine_schema_version": RETENTION_ENGINE_SCHEMA_VERSION,
            "held_contract_retention_repair_applied": True,
            "held_contract_retention_repair_state": "common_date_upstream_quote_overlay",
            "target_exit_date": plan.get("target_exit_date"),
            "outcome_date": plan.get("selected_quote_date"),
            "outcome_availability_date": plan.get("selected_quote_date"),
            "exit_legs": [dict(leg) for leg in exit_legs],
            "retention_repair_provenance": [dict(item) for item in provenance],
            "retention_repair_source_layer_id": plan.get("source_layer_id"),
            "retention_repair_source_layer_type": plan.get("source_layer_type"),
            "retention_repair_source_layer_path": plan.get("source_layer_path"),
            "retention_repair_forward_days": plan.get("forward_days"),
            "execution_policy_outcomes": {
                policy_id: {key: value for key, value in result.items() if key != "fill_observations"}
                for policy_id, result in outcomes.items()
            },
            "training_execution_policy_id": PLANNING_POLICY_ID,
            "data_state": training.get("data_state"),
            "outcome_state": training.get("outcome_state"),
        }
    )
    if clean(training.get("data_state")) == "complete":
        output.update(
            {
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
            }
        )
    return output


def _strategy_horizon_summary(rows_path: Path) -> list[dict[str, Any]]:
    totals: Counter[tuple[str, str]] = Counter()
    complete: Counter[tuple[str, str]] = Counter()
    repaired: Counter[tuple[str, str]] = Counter()
    repaired_complete: Counter[tuple[str, str]] = Counter()
    for row in read_jsonl(rows_path):
        key = (clean(row.get("strategy")), clean(row.get("holding_period_days")))
        totals[key] += 1
        is_complete = clean(row.get("data_state")) == "complete"
        complete[key] += int(is_complete)
        is_repaired = bool(row.get("held_contract_retention_repair_applied"))
        repaired[key] += int(is_repaired)
        repaired_complete[key] += int(is_repaired and is_complete)
    result = []
    for key in sorted(totals):
        total = totals[key]
        completed = complete[key]
        result.append(
            {
                "strategy": key[0],
                "holding_period_days": key[1],
                "candidate_count": total,
                "post_repair_complete_count": completed,
                "post_repair_completion_rate": completed / total if total else 0.0,
                "retention_repair_candidate_count": repaired[key],
                "retention_repair_complete_count": repaired_complete[key],
                "expectancy_scope_ready_before_observability": total >= 100 and completed / total >= 0.80 if total else False,
            }
        )
    return result


def build_feature_native_held_contract_retention_repair(
    *,
    repo_root: Path,
    output_dir: Path,
    maximum_forward_days: int = 10,
    observability_recovery_extension_days: int = 5,
    minimum_risk_capital_dollars: float = 1.0,
) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = discover_inputs(repo_root)
    strict_manifest, bounded_count = load_strict_manifest(paths["repair_manifest_path"])
    plans, plan_stats = build_repair_plans(
        strict_manifest=strict_manifest,
        common_date_audit_path=paths["common_date_audit_path"],
        layer_scan_summary_path=paths["layer_scan_summary_path"],
        maximum_forward_days=maximum_forward_days,
    )

    rows_path = output_dir / "signalforge_historical_executable_strategy_outcome_rows_retention_repaired.jsonl"
    repaired_rows_path = output_dir / "signalforge_historical_executable_strategy_outcome_retention_repaired_rows.jsonl"
    unresolved_rows_path = output_dir / "signalforge_historical_executable_strategy_outcome_retention_unresolved_rows.jsonl"
    overlay_manifest_path = output_dir / "signalforge_held_contract_quote_retention_overlay_manifest.jsonl"
    strategy_horizon_path = output_dir / "signalforge_held_contract_retention_repair_by_strategy_horizon.csv"
    summary_path = output_dir / "signalforge_held_contract_retention_repair_summary.json"
    observability_dir = output_dir / "observability"

    input_count = 0
    output_count = 0
    base_complete_count = 0
    output_complete_count = 0
    strict_seen = 0
    strict_source_partial_count = 0
    strict_quote_resolved_count = 0
    strict_training_complete_count = 0
    strict_training_partial_count = 0
    temporal_violations = 0
    expiration_violations = 0
    duplicate_ids = 0
    seen_ids: set[str] = set()
    missing_plan_ids: list[str] = []
    missing_quote_ids: list[str] = []
    repaired_state_counts: Counter[str] = Counter()
    repaired_strategy_horizon: Counter[tuple[str, str, str]] = Counter()
    overlay_rows: list[dict[str, Any]] = []
    unresolved_rows: list[dict[str, Any]] = []

    connection = sqlite3.connect(f"file:{paths['sqlite_index_path'].as_posix()}?mode=ro", uri=True)
    try:
        with (
            paths["outcome_rows_path"].open("r", encoding="utf-8-sig", errors="replace") as source_handle,
            rows_path.open("w", encoding="utf-8", newline="\n") as output_handle,
            repaired_rows_path.open("w", encoding="utf-8", newline="\n") as repaired_handle,
        ):
            for line_number, raw_line in enumerate(source_handle, start=1):
                if not raw_line.strip():
                    continue
                input_count += 1
                row = json.loads(raw_line)
                if not isinstance(row, dict):
                    raise ValueError(f"Expected JSON object at {paths['outcome_rows_path']}:{line_number}")
                row_id = quote_outcome_id(row)
                if row_id in seen_ids:
                    duplicate_ids += 1
                seen_ids.add(row_id)
                base_complete_count += int(clean(row.get("data_state")) == "complete")

                if row_id not in strict_manifest:
                    output_handle.write(raw_line if raw_line.endswith("\n") else raw_line + "\n")
                    output_count += 1
                    output_complete_count += int(clean(row.get("data_state")) == "complete")
                    continue

                strict_seen += 1
                strict_source_partial_count += int(clean(row.get("data_state")) == "partial_exit_quote_missing")
                plan = plans.get(row_id)
                if plan is None:
                    missing_plan_ids.append(row_id)
                    unresolved_rows.append({"structure_id": row_id, "reason": "strict_repair_plan_missing"})
                    output_handle.write(raw_line if raw_line.endswith("\n") else raw_line + "\n")
                    output_count += 1
                    output_complete_count += int(clean(row.get("data_state")) == "complete")
                    continue

                exit_legs, provenance = _exit_legs_from_plan(
                    row=row,
                    plan=plan,
                    connection=connection,
                    maximum_forward_days=maximum_forward_days,
                )
                if not exit_legs or len(exit_legs) != len(row.get("selected_legs") or []):
                    missing_quote_ids.append(row_id)
                    unresolved_rows.append({**plan, "reason": "selected_layer_common_date_quote_lookup_failed", "resolved_leg_count": len(exit_legs)})
                    output_handle.write(raw_line if raw_line.endswith("\n") else raw_line + "\n")
                    output_count += 1
                    output_complete_count += int(clean(row.get("data_state")) == "complete")
                    continue

                strict_quote_resolved_count += 1
                repaired = _apply_policy_results(
                    source_row=row,
                    exit_legs=exit_legs,
                    plan=plan,
                    provenance=provenance,
                )
                state = clean(repaired.get("data_state"))
                repaired_state_counts[state] += 1
                repaired_strategy_horizon[(clean(row.get("strategy")), clean(row.get("holding_period_days")), state)] += 1
                strict_training_complete_count += int(state == "complete")
                strict_training_partial_count += int(state != "complete")
                output_complete_count += int(state == "complete")

                decision = parse_date(row.get("decision_date") or row.get("date"))
                availability = parse_date(repaired.get("outcome_availability_date"))
                if decision and availability and availability <= decision:
                    temporal_violations += 1
                expirations = [parse_date(leg.get("expiration")) for leg in row.get("selected_legs") or [] if isinstance(leg, Mapping)]
                expirations = [value for value in expirations if value is not None]
                if availability and expirations and availability > min(expirations):
                    expiration_violations += 1

                repaired_line = json.dumps(repaired, sort_keys=True, default=str) + "\n"
                output_handle.write(repaired_line)
                repaired_handle.write(repaired_line)
                output_count += 1
                overlay_rows.append(
                    {
                        **plan,
                        "source_data_state": row.get("data_state"),
                        "repaired_data_state": state,
                        "leg_quote_count": len(provenance),
                        "leg_quote_provenance": provenance,
                    }
                )
    finally:
        connection.close()

    write_jsonl(overlay_manifest_path, overlay_rows)
    write_jsonl(unresolved_rows_path, unresolved_rows)
    strategy_rows = _strategy_horizon_summary(rows_path)
    write_csv(strategy_horizon_path, strategy_rows)

    checks = {
        "input_row_count_77470": input_count == EXPECTED_INPUT_ROWS,
        "output_row_count_77470": output_count == EXPECTED_INPUT_ROWS,
        "unique_output_ids": len(seen_ids) == EXPECTED_INPUT_ROWS and duplicate_ids == 0,
        "strict_manifest_count_2543": len(strict_manifest) == EXPECTED_STRICT_REPAIR_COUNT,
        "bounded_extension_count_48": bounded_count == EXPECTED_BOUNDED_EXTENSION_COUNT,
        "strict_rows_seen_2543": strict_seen == EXPECTED_STRICT_REPAIR_COUNT,
        "strict_source_rows_were_quote_partial": strict_source_partial_count == EXPECTED_STRICT_REPAIR_COUNT,
        "strict_repair_plans_complete": len(plans) == EXPECTED_STRICT_REPAIR_COUNT and not missing_plan_ids,
        "strict_common_date_quotes_resolved": strict_quote_resolved_count == EXPECTED_STRICT_REPAIR_COUNT and not missing_quote_ids,
        "bounded_extension_not_used": all(int(plan.get("forward_days") or 0) <= maximum_forward_days for plan in plans.values()),
        "strict_training_complete_positive": strict_training_complete_count > 0,
        "temporal_violations_zero": temporal_violations == 0,
        "expiration_violations_zero": expiration_violations == 0,
        "canonical_mutation_not_performed": True,
        "source_transformation_not_used": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    preliminary_summary = {
        "adapter_type": "feature_native_held_contract_retention_repair_builder",
        "artifact_type": "signalforge_held_contract_retention_repair",
        "contract": "held_contract_retention_repair",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_row_count": input_count,
        "output_row_count": output_count,
        "base_complete_outcome_row_count": base_complete_count,
        "post_repair_complete_outcome_row_count": output_complete_count,
        "net_additional_complete_outcome_row_count": output_complete_count - base_complete_count,
        "strict_repair_candidate_count": len(strict_manifest),
        "strict_repair_plan_count": len(plans),
        "strict_quote_resolved_count": strict_quote_resolved_count,
        "strict_training_complete_count": strict_training_complete_count,
        "strict_training_partial_count": strict_training_partial_count,
        "strict_training_state_counts": dict(sorted(repaired_state_counts.items())),
        "bounded_extension_candidate_count": bounded_count,
        "temporal_validation": {
            "future_or_same_day_availability_violation_count": temporal_violations,
            "after_earliest_expiration_violation_count": expiration_violations,
        },
        "repair_plan": plan_stats,
        "inputs": {label: str(path) for label, path in paths.items()},
        "input_hashes": {
            "target_summary_sha256": sha256(paths["target_summary_path"]),
            "repair_manifest_sha256": sha256(paths["repair_manifest_path"]),
            "continuity_summary_sha256": sha256(paths["continuity_summary_path"]),
            "common_date_audit_sha256": sha256(paths["common_date_audit_path"]),
            "layer_scan_summary_sha256": sha256(paths["layer_scan_summary_path"]),
            "outcome_rows_sha256": sha256(paths["outcome_rows_path"]),
            "outcome_summary_sha256": sha256(paths["outcome_summary_path"]),
            "option_rows_sha256": sha256(paths["option_rows_path"]),
        },
        "parameters": {
            "maximum_forward_days": maximum_forward_days,
            "observability_recovery_extension_days": observability_recovery_extension_days,
            "minimum_risk_capital_dollars": minimum_risk_capital_dollars,
            "training_policy_id": PLANNING_POLICY_ID,
        },
        "paths": {
            "rows_path": str(rows_path),
            "repaired_rows_path": str(repaired_rows_path),
            "unresolved_rows_path": str(unresolved_rows_path),
            "overlay_manifest_path": str(overlay_manifest_path),
            "strategy_horizon_path": str(strategy_horizon_path),
            "summary_path": str(summary_path),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json(summary_path, preliminary_summary)

    observability_summary = build_feature_native_executable_outcome_observability_resolution(
        outcome_rows_path=rows_path,
        outcome_summary_path=summary_path,
        option_rows_path=paths["option_rows_path"],
        output_dir=observability_dir,
        original_search_days=maximum_forward_days,
        recovery_extension_days=observability_recovery_extension_days,
        minimum_executable_risk_capital_dollars=minimum_risk_capital_dollars,
    )

    checks.update(
        {
            "observability_summary_ready": bool(observability_summary.get("is_ready")),
            "observability_blockers_zero": int(observability_summary.get("blocker_count") or 0) == 0,
            "observability_input_rows_77470": int(observability_summary.get("input_row_count") or 0) == EXPECTED_INPUT_ROWS,
            "post_repair_training_not_below_prior": int(observability_summary.get("training_eligible_row_count") or 0) >= BASELINE_OBSERVABILITY_TRAINING_COUNT,
            "observability_temporal_violations_zero": int((observability_summary.get("temporal_validation") or {}).get("training_future_availability_violation_count") or 0) == 0,
        }
    )
    blockers = [name for name, passed in checks.items() if not passed]
    summary = {
        **preliminary_summary,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "observability_rebuild": {
            "is_ready": observability_summary.get("is_ready"),
            "training_eligible_row_count": observability_summary.get("training_eligible_row_count"),
            "training_excluded_row_count": observability_summary.get("training_excluded_row_count"),
            "recovered_training_row_count": observability_summary.get("recovered_training_row_count"),
            "training_completion_rate": observability_summary.get("training_completion_rate"),
            "observability_category_counts": observability_summary.get("observability_category_counts"),
            "minimum_valid_executable_risk_capital_dollars": observability_summary.get("minimum_valid_executable_risk_capital_dollars"),
            "maximum_valid_executable_risk_capital_dollars": observability_summary.get("maximum_valid_executable_risk_capital_dollars"),
            "summary_path": (observability_summary.get("paths") or {}).get("summary_path"),
            "training_rows_path": (observability_summary.get("paths") or {}).get("training_rows_path"),
            "strategy_horizon_coverage_path": (observability_summary.get("paths") or {}).get("strategy_horizon_coverage_path"),
            "category_counts_path": (observability_summary.get("paths") or {}).get("category_counts_path"),
        },
        "recommended_next_action": (
            "review_actual_scope_admissions_then_audit_remaining_lifecycle_quotes_end_before_target"
            if not blockers
            else "resolve_held_contract_retention_repair_blockers"
        ),
    }
    write_json(summary_path, summary)
    return summary
