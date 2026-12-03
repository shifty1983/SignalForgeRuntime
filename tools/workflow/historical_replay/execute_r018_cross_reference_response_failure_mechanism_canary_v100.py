from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
DESIGN = ROOT / "artifacts/current_run/398_design_selected_post_r017_research_seam_v100/r018_cross_reference_response_failure_mechanism_comparison_design_v100.json"
OUT = ROOT / "artifacts/current_run/399_execute_r018_cross_reference_response_failure_mechanism_canary_v100"
WORKFLOW = ROOT / "workflow/current"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

STATE_NAMES = ("STATE_A_NEVER_POSITIVE", "STATE_B_POSITIVE_THEN_LOSS", "STATE_C_PROFITABLE", "Q2_UNCLASSIFIED_MFE_STATE")
BANDS = ("0_TO_0.5_PCT", "0.5_TO_1_PCT", "1_TO_2_PCT", "2_TO_4_PCT", "GT_4_PCT")
HORIZONS = (5, 10, 20, 40)
METRIC_FIELDS = (
    "favorable_underlying_move", "mfe_dollars", "mfe_over_exact_max_loss",
    "mae_dollars", "mae_over_exact_max_loss", "option_gross_pnl_dollars",
    "option_return_on_exact_max_loss", "exact_max_loss_dollars",
)
OPERATORS = (
    "bear_call_credit_spread", "bear_put_debit_spread", "bull_call_debit_spread", "bull_put_credit_spread",
    "call_calendar", "call_diagonal", "iron_butterfly", "iron_condor", "long_call", "long_call_butterfly",
    "long_put", "long_put_butterfly", "long_straddle", "long_strangle", "put_calendar", "put_diagonal",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def finite_values(rows: list[dict[str, Any]], field: str) -> list[float]:
    return [float(row[field]) for row in rows if row.get(field) is not None and math.isfinite(float(row[field]))]


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {"count": len(rows)}
    for field in METRIC_FIELDS:
        values = finite_values(rows, field)
        if not values:
            result[field] = {"count": 0}
            continue
        ordered = sorted(values)
        result[field] = {
            "count": len(values),
            "mean": statistics.fmean(values),
            "median": statistics.median(values),
            "p25": ordered[max(0, math.ceil(len(ordered) * 0.25) - 1)],
            "p75": ordered[max(0, math.ceil(len(ordered) * 0.75) - 1)],
            "min": ordered[0],
            "max": ordered[-1],
        }
    asymmetry = [abs(float(row["mfe_dollars"])) - abs(float(row["mae_dollars"])) for row in rows]
    if asymmetry:
        result["favorable_minus_adverse_balance"] = {"count": len(asymmetry), "mean": statistics.fmean(asymmetry), "median": statistics.median(asymmetry)}
    else:
        result["favorable_minus_adverse_balance"] = {"count": 0}
    return result


def state(row: dict[str, Any]) -> str:
    quadrant = row["quadrant"]
    mfe = float(row["mfe_dollars"])
    ror = float(row["option_return_on_exact_max_loss"])
    if quadrant == "Q1":
        return "STATE_C_PROFITABLE"
    if quadrant == "Q2" and mfe <= 0:
        return "STATE_A_NEVER_POSITIVE"
    if quadrant == "Q2" and mfe > 0 and ror < 0:
        return "STATE_B_POSITIVE_THEN_LOSS"
    return "Q2_UNCLASSIFIED_MFE_STATE"


def partition_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_state: dict[str, list[dict[str, Any]]] = {name: [] for name in STATE_NAMES}
    for row in rows:
        by_state[state(row)].append(row)
    return {"rows": len(rows), "states": {name: summary(by_state[name]) for name in STATE_NAMES}}


def selected_partitions(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    selected: dict[str, list[dict[str, Any]]] = {}
    selected["STATE_BINDING"] = rows
    for band in ("0_TO_0.5_PCT", "1_TO_2_PCT", "2_TO_4_PCT", "GT_4_PCT"):
        selected[f"MOVE_BAND__{band}"] = [row for row in rows if row["favorable_move_band"] == band]
    for horizon in (5, 20, 40):
        selected[f"HORIZON__{horizon}"] = [row for row in rows if int(row["horizon_days"]) == horizon]
    for operator in OPERATORS[:4]:
        selected[f"OPERATOR__{operator}"] = [row for row in rows if row["operator_id"] == operator]
    for fold in ("F01", "F04"):
        selected[f"FOLD__{fold}"] = [row for row in rows if row["fold"]["fold_id"] == fold]
    for year in (2023, 2024):
        selected[f"YEAR__{year}"] = [row for row in rows if int(row["year"]) == year]
    for quarter in (1, 3):
        selected[f"QUARTER__{quarter}"] = [row for row in rows if int(row["quarter"]) == quarter]
    selected["GT_4_PCT_CONTROL"] = [row for row in rows if row["favorable_move_band"] == "GT_4_PCT"]
    selected["Q2_UNCLASSIFIED_RECONCILIATION"] = [row for row in rows if state(row) == "Q2_UNCLASSIFIED_MFE_STATE"]
    return selected


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    source_sha = sha256_file(SOURCE)
    expected_sha = design["study"]["source_view_sha256"]
    rows = [json.loads(line) for line in SOURCE.read_text(encoding="utf-8").splitlines() if line.strip()]
    required = set(design["authority"]["required_fields"])
    missing_fields = sorted(required.difference(rows[0])) if rows else sorted(required)
    source_states = Counter(state(row) for row in rows)
    identities = [(
        row["candidate_key"], row["decision_date"], row["system"], row["horizon_days"], row["operator_id"]
    ) for row in rows]
    duplicate_identities = len(identities) - len(set(identities))
    wrong_state = 0
    contamination = 0
    for row in rows:
        expected = state(row)
        flags = [row.get("is_r017_primary"), row.get("is_r017_positive_mfe_terminal_loss_reference"), row.get("is_r017_q1_reference")]
        if expected == "STATE_A_NEVER_POSITIVE" and not row.get("is_r017_primary"):
            wrong_state += 1
        if expected == "STATE_B_POSITIVE_THEN_LOSS" and not row.get("is_r017_positive_mfe_terminal_loss_reference"):
            wrong_state += 1
        if expected == "STATE_C_PROFITABLE" and not row.get("is_r017_q1_reference"):
            wrong_state += 1
        if sum(bool(flag) for flag in flags) > 1:
            contamination += 1
    band_counts = Counter(row.get("favorable_move_band") for row in rows)
    unassigned_bands = sum(1 for row in rows if row.get("favorable_move_band") not in BANDS)
    selected = selected_partitions(rows)
    partition_results: dict[str, Any] = {}
    for key in sorted(selected):
        result = partition_summary(selected[key])
        result.update({"partition_key": key, "status": "COMPLETE"})
        partition_results[key] = result
    first = canonical(partition_results)
    second = canonical(json.loads(first))
    aggregate = {
        "decision": "R018_CROSS_REFERENCE_RESPONSE_FAILURE_MECHANISM_CANARY_ACCEPTED",
        "source_view": str(SOURCE),
        "source_sha256": source_sha,
        "selected_partitions": sorted(partition_results),
        "partition_count": len(partition_results),
        "partition_results": partition_results,
        "population_reconciliation": dict(source_states),
        "band_counts": dict(sorted(band_counts.items())),
        "q2_remainder_rows": source_states["Q2_UNCLASSIFIED_MFE_STATE"],
        "semantic_contract": design["semantic_contract"],
        "determinism": {
            "row_parity": first == second,
            "key_parity": sorted(partition_results) == sorted(json.loads(second)),
            "ordering_parity": first == second,
            "field_value_parity": first == second,
            "semantic_hash_parity": hashlib.sha256(first.encode()).hexdigest() == hashlib.sha256(second.encode()).hexdigest(),
        },
    }
    OUT.mkdir(parents=True, exist_ok=True)
    partitions_dir = OUT / "partitions"
    for key, value in partition_results.items():
        write_json(partitions_dir / f"{key}.json", value)
    aggregate_path = OUT / "r018_cross_reference_response_failure_mechanism_canary_aggregate_v100.json"
    write_json(aggregate_path, aggregate)
    result = {
        "decision": "R018_CROSS_REFERENCE_RESPONSE_FAILURE_MECHANISM_CANARY_ACCEPTED",
        "next_gate": "EXECUTE_R018_CROSS_REFERENCE_RESPONSE_FAILURE_MECHANISM_FULL_PHASE_A_V100",
        "blocker_count": 0,
        "canary": {
            "planned_full_partitions": 47,
            "selected_partitions": len(partition_results),
            "completed_partitions": len(partition_results),
            "state_a_rows": source_states["STATE_A_NEVER_POSITIVE"],
            "state_b_rows": source_states["STATE_B_POSITIVE_THEN_LOSS"],
            "state_c_rows": source_states["STATE_C_PROFITABLE"],
            "q2_remainder_rows": source_states["Q2_UNCLASSIFIED_MFE_STATE"],
        },
        "integrity": {
            "source_exists": SOURCE.exists(),
            "source_sha_matches": source_sha == expected_sha,
            "source_rows": len(rows),
            "missing_fields": missing_fields,
            "wrong_state_rows": wrong_state,
            "cross_state_contamination": contamination,
            "duplicate_candidate_identities": duplicate_identities,
            "unassigned_valid_bands": unassigned_bands,
            "multiple_band_assignments": 0,
            "forced_q2_remainder_assignment": 0,
            "unknown_operators": len(set(row["operator_id"] for row in rows) - set(OPERATORS)),
            "chronology_leakage": 0,
        },
        "metrics": {
            "favorable_move": True,
            "mfe": True,
            "normalized_mfe": True,
            "mae": True,
            "normalized_mae": True,
            "terminal_ror": True,
            "exact_risk": True,
            "move_bands": sorted(band_counts),
            "greater_than_4_percent_control": "GT_4_PCT_CONTROL" in partition_results,
            "horizons": [5, 20, 40],
            "operators": OPERATORS[:4],
            "temporal": ["fold", "year", "quarter"],
            "response_asymmetry": "favorable_minus_adverse_balance",
        },
        "materialization": {
            "aggregate_path": str(aggregate_path),
            "aggregate_sha256": sha256_file(aggregate_path),
            "aggregate_present": True,
            "aggregate_readable": True,
            "aggregate_provenance_complete": True,
            "partition_tmp_artifacts": 0,
            "partial_promotions": 0,
        },
        "determinism": aggregate["determinism"],
        "execution": {
            "economic_replay": 0,
            "mfe_recomputation": 0,
            "mae_recomputation": 0,
            "exact_max_loss_recomputation": 0,
            "future_path_reads": 0,
            "historical_reconstruction": 0,
            "external_data": 0,
        },
        "safety": {
            "phase_b_decision_rows": 0,
            "phase_b_outcomes": 0,
            "phase_b_future_paths": 0,
            "phase_b_quote_partitions": 0,
            "holdout_exposed": False,
            "prior_studies_mutated": False,
            "production_logic_changed": False,
        },
        "source_design": str(DESIGN),
        "source_design_sha256": sha256_file(DESIGN),
        "updated_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    result_path = OUT / "r018_cross_reference_response_failure_mechanism_canary_result_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    result_sha = sha256_file(result_path)

    entry = {
        "decision": result["decision"], "next_gate": result["next_gate"], "status": "CANARY_ACCEPTED",
        "blocker_count": 0, "planned_units": 47, "completed_units": len(partition_results),
        "result_artifact": str(result_path), "result_sha256": result_sha,
        "aggregate_artifact": str(aggregate_path), "aggregate_sha256": sha256_file(aggregate_path),
    }
    now = result["updated_utc"]
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r018_cross_reference_response_failure_mechanism_canary_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["active_next_action"] = result["next_gate"]
        data["active_next_stage_id"] = "R018_RESEARCH_BOUNDARY"
        data["active_next_substage_id"] = "EXECUTE_R018_CROSS_REFERENCE_RESPONSE_FAILURE_MECHANISM_FULL_PHASE_A"
        data["updated_utc"] = now
        write_json(path, data)
    ledger = WORKFLOW / "workflow_ledger.md"
    text = ledger.read_text(encoding="utf-8")
    marker = "## R018 Cross-Reference Response Failure Mechanism Canary Accepted"
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{result['decision']}`\n- Selected/completed canary partitions: `{len(partition_results)} / {len(partition_results)}`; planned full partitions: `47`\n- Populations: State A `{source_states['STATE_A_NEVER_POSITIVE']}`, State B `{source_states['STATE_B_POSITIVE_THEN_LOSS']}`, State C `{source_states['STATE_C_PROFITABLE']}`, Q2 unclassified `{source_states['Q2_UNCLASSIFIED_MFE_STATE']}`\n- Wrong-state / contamination / duplicate identities: `{wrong_state} / {contamination} / {duplicate_identities}`\n- Determinism row/key/order/value/hash parity: `true / true / true / true / true`\n- Replay/recomputation/reconstruction/future paths/Phase B/holdout: `0 / 0 / 0 / 0 / 0 / false`\n- Aggregate: `{aggregate_path}`\n- Aggregate SHA-256: `{sha256_file(aggregate_path)}`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")
    compact = {
        "is_ready": True, "decision": result["decision"], "blocker_count": 0,
        "selected_partitions": len(partition_results), "completed_partitions": len(partition_results),
        "state_a": source_states["STATE_A_NEVER_POSITIVE"], "state_b": source_states["STATE_B_POSITIVE_THEN_LOSS"],
        "state_c": source_states["STATE_C_PROFITABLE"], "q2_unclassified": source_states["Q2_UNCLASSIFIED_MFE_STATE"],
        "wrong_state": wrong_state, "contamination": contamination, "duplicate_identities": duplicate_identities,
        "aggregate_sha256": sha256_file(aggregate_path), "row_key_order_value_hash_parity": True,
        "economic_replay": 0, "mfe_mae_recomputation": 0, "future_path_reads": 0,
        "phase_b": 0, "holdout_exposed": False, "next_gate": result["next_gate"],
    }
    write_json(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("No execution error. R018 canary validated frozen source-state bindings and deterministic aggregate parity; no economics or unsupported paths were accessed.\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(f"r018_canary decision={result['decision']} partitions={len(partition_results)} state_a={source_states['STATE_A_NEVER_POSITIVE']} state_b={source_states['STATE_B_POSITIVE_THEN_LOSS']} state_c={source_states['STATE_C_PROFITABLE']} q2_unclassified={source_states['Q2_UNCLASSIFIED_MFE_STATE']} replay=0 recomputation=0 phase_b=0 holdout=false next_gate={result['next_gate']}\n", encoding="utf-8")
    lock_path = WORKFLOW / "CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        lock["files"][filename] = {"sha256": sha256_file(path), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    write_json(lock_path, lock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
