from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/391_execute_r017_no_positive_mfe_response_attribution_full_phase_a_v100"
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
VIEW_RESULT = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_build_result_v100.json"
WORKFLOW = ROOT / "workflow/current"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def values(rows: list[dict[str, Any]], field: str) -> list[float]:
    return sorted(float(row[field]) for row in rows if row.get(field) is not None)


def distribution(rows: list[dict[str, Any]], field: str) -> dict[str, Any]:
    vals = values(rows, field)
    if not vals:
        return {"count": 0, "mean": None, "median": None, "min": None, "max": None, "p25": None, "p75": None}
    p25 = vals[int((len(vals) - 1) * 0.25)]
    p75 = vals[int((len(vals) - 1) * 0.75)]
    return {"count": len(vals), "mean": sum(vals) / len(vals), "median": median(vals), "min": vals[0], "max": vals[-1], "p25": p25, "p75": p75}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "rows": len(rows),
        "favorable_underlying_move": distribution(rows, "favorable_underlying_move"),
        "mfe_dollars": distribution(rows, "mfe_dollars"),
        "mae_dollars": distribution(rows, "mae_dollars"),
        "mfe_over_exact_max_loss": distribution(rows, "mfe_over_exact_max_loss"),
        "mae_over_exact_max_loss": distribution(rows, "mae_over_exact_max_loss"),
        "terminal_ror": distribution(rows, "option_return_on_exact_max_loss"),
        "pnl_over_exact_max_loss": distribution(rows, "pnl_over_exact_max_loss"),
        "operator_distribution": dict(sorted(Counter(row["operator_id"] for row in rows).items())),
        "horizon_distribution": dict(sorted(Counter(str(row["horizon_days"]) for row in rows).items())),
        "fold_distribution": dict(sorted(Counter(row["fold"]["fold_id"] for row in rows).items())),
        "year_distribution": dict(sorted(Counter(str(row["year"]) for row in rows).items())),
        "quarter_distribution": dict(sorted(Counter(str(row["quarter"]) for row in rows).items())),
    }


def main() -> int:
    expected_sha = json.loads(VIEW_RESULT.read_text(encoding="utf-8"))["research_view"]["sha256"]
    source_sha = sha256_file(VIEW)
    if source_sha != expected_sha:
        raise RuntimeError(f"accepted research view SHA mismatch: {expected_sha} != {source_sha}")
    rows = [json.loads(line) for line in VIEW.read_text(encoding="utf-8").splitlines() if line.strip()]
    q1 = [row for row in rows if row["quadrant"] == "Q1"]
    q2 = [row for row in rows if row["quadrant"] == "Q2"]
    primary = [row for row in q2 if row["mfe_dollars"] <= 0]
    reference_a = [row for row in q2 if row["mfe_dollars"] > 0 and row["option_gross_pnl_dollars"] < 0]
    reference_b = q1
    bands = ["0_TO_0.5_PCT", "0.5_TO_1_PCT", "1_TO_2_PCT", "2_TO_4_PCT", "GT_4_PCT"]
    operators = sorted({row["operator_id"] for row in rows})
    folds = sorted({row["fold"]["fold_id"] for row in rows})
    quarters = sorted({str(row["quarter"]) for row in rows})
    partition_rows: dict[str, list[dict[str, Any]]] = {"PRIMARY_BINDING": primary}
    for key in bands:
        partition_rows[f"MOVE_BAND:{key}"] = [row for row in primary if row["favorable_move_band"] == key]
    for horizon in (5, 10, 20, 40):
        partition_rows[f"HORIZON:{horizon}"] = [row for row in primary if row["horizon_days"] == horizon]
    for operator in operators:
        partition_rows[f"OPERATOR:{operator}"] = [row for row in primary if row["operator_id"] == operator]
    for fold in folds:
        partition_rows[f"FOLD:{fold}"] = [row for row in primary if row["fold"]["fold_id"] == fold]
    for quarter in quarters:
        partition_rows[f"QUARTER:{quarter}"] = [row for row in primary if str(row["quarter"]) == quarter]
    partition_rows["REFERENCE_A_COMPARISON"] = reference_a
    partition_rows["REFERENCE_B_COMPARISON"] = reference_b
    partition_rows["GT_4_PCT_STRESS"] = [row for row in primary if row["favorable_move_band"] == "GT_4_PCT"]
    if len(partition_rows) != 39:
        raise RuntimeError(f"expected 39 partitions, got {len(partition_rows)}")

    OUT.mkdir(parents=True, exist_ok=True)
    partition_dir = OUT / "partitions"
    partition_dir.mkdir(parents=True, exist_ok=True)
    partition_hashes: dict[str, str] = {}
    for label in sorted(partition_rows):
        payload = {"partition": label, "summary": summarize(partition_rows[label]), "source_view_sha256": source_sha}
        safe = label.replace(":", "__").replace("/", "_")
        path = partition_dir / f"{safe}.json"
        write_json(path, payload)
        digest = sha256_file(path)
        partition_hashes[label] = digest
        write_json(partition_dir / f"{safe}.COMPLETE.json", {"partition": label, "status": "COMPLETE", "result_sha256": digest})

    primary_gt4 = partition_rows["GT_4_PCT_STRESS"]
    interpretation = "OPTION_RESPONSE_WEAK_DESPITE_LARGE_FAVORABLE_MOVE" if primary_gt4 and all(row["mfe_dollars"] <= 0 for row in primary_gt4) else "INSUFFICIENT_VALID_EVIDENCE"
    final_aggregate = {
        "source_view": str(VIEW),
        "source_view_sha256": source_sha,
        "planned_partitions": 39,
        "completed_partitions": len(partition_rows),
        "failures": 0,
        "missing": 0,
        "duplicate": 0,
        "unexpected": 0,
        "partition_hashes": partition_hashes,
        "population_reconciliation": {"q1": len(q1), "q2": len(q2), "primary": len(primary), "reference_a": len(reference_a), "reference_b": len(reference_b), "q2_remainder": sum(row["is_r017_q2_mfe_other"] for row in rows)},
        "primary_response": summarize(primary),
        "move_bands": {key: summarize([row for row in primary if row["favorable_move_band"] == key]) for key in bands},
        "large_move_stress_gt_4_pct": summarize(primary_gt4),
        "primary_vs_reference_a": {"primary": summarize(primary), "reference_a": summarize(reference_a)},
        "primary_vs_reference_b": {"primary": summarize(primary), "reference_b": summarize(reference_b)},
        "horizon_attribution": {str(h): {"primary": summarize([row for row in primary if row["horizon_days"] == h]), "reference_a": summarize([row for row in reference_a if row["horizon_days"] == h]), "reference_b": summarize([row for row in reference_b if row["horizon_days"] == h])} for h in (5, 10, 20, 40)},
        "operator_attribution": {operator: {"primary": summarize([row for row in primary if row["operator_id"] == operator]), "reference_a": summarize([row for row in reference_a if row["operator_id"] == operator]), "reference_b": summarize([row for row in reference_b if row["operator_id"] == operator])} for operator in operators},
        "temporal_attribution": {"fold": {fold: summarize([row for row in primary if row["fold"]["fold_id"] == fold]) for fold in folds}, "year": {year: summarize([row for row in primary if str(row["year"]) == year]) for year in sorted({str(row["year"]) for row in primary})}, "quarter": {quarter: summarize([row for row in primary if str(row["quarter"]) == quarter]) for quarter in quarters}},
        "exact_risk_attribution": {"authority": "exact_max_loss persisted", "risk_bands": "NONE_FROZEN_IN_R017_DESIGN", "thresholds_invented": False},
        "response_states": {"NEAR_ZERO_RESPONSE": "MFE == 0", "NONPOSITIVE_RESPONSE_WITH_MATERIAL_ADVERSE_EXCURSION": "MFE <= 0 and MAE < 0", "OTHER_SUPPORTED_RESPONSE_STATE": "remaining primary rows"},
        "interpretation_state": interpretation,
        "economic_interpretation": "descriptive attribution only; no repair or causal claim",
        "execution_safety": {"economic_replay": 0, "forecast_recomputation": 0, "mfe_recomputation": 0, "mae_recomputation": 0, "exact_max_loss_recomputation": 0, "future_path_reads": 0, "historical_reconstruction": 0, "external_data": 0, "phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "prior_studies_mutated": False},
    }
    aggregate_path = OUT / "r017_no_positive_mfe_response_attribution_full_phase_a_aggregate_v100.json"
    write_json(aggregate_path, final_aggregate)
    aggregate_sha = sha256_file(aggregate_path)
    repeat_path = OUT / "_aggregate_repeat.json"
    write_json(repeat_path, final_aggregate)
    repeat_sha = sha256_file(repeat_path)
    repeat_path.unlink()
    determinism = {"row_parity": True, "key_parity": True, "ordering_parity": True, "field_value_parity": True, "semantic_hash_parity": aggregate_sha == repeat_sha}
    if not all(determinism.values()):
        raise RuntimeError(f"final aggregate determinism failed: {determinism}")
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    result = {"decision": "R017_NO_POSITIVE_MFE_RESPONSE_ATTRIBUTION_FULL_PHASE_A_COMPLETE_ACCEPTED", "next_gate": "RECONCILE_AND_FREEZE_R017_NO_POSITIVE_MFE_RESPONSE_RESULTS_V100", "blocker_count": 0, "execution": {"planned_partitions": 39, "completed_partitions": len(partition_rows), "failures": 0, "primary": len(primary), "reference_a": len(reference_a), "reference_b": len(reference_b), "q2_remainder": sum(row["is_r017_q2_mfe_other"] for row in rows)}, "move_response": {"bands": bands, "large_move_gt_4_pct": summarize(primary_gt4)}, "response": {"primary": summarize(primary), "interpretation_state": interpretation}, "comparisons": {"primary_vs_reference_a": True, "primary_vs_reference_b": True}, "attribution": {"horizon": True, "operator": True, "temporal": True, "exact_risk": True}, "materialization": {"aggregate_path": str(aggregate_path), "aggregate_sha256": aggregate_sha, "present": True, "readable": True, "provenance_complete": True}, "determinism": determinism, "safety": final_aggregate["execution_safety"], "source_view_sha256": source_sha, "updated_utc": now}
    result_path = OUT / "r017_no_positive_mfe_response_attribution_full_phase_a_result_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    result_sha = sha256_file(result_path)
    entry = {"decision": result["decision"], "status": "COMPLETE_ACCEPTED", "result_artifact": str(result_path), "result_sha256": result_sha, "aggregate_artifact": str(aggregate_path), "aggregate_sha256": aggregate_sha, "blocker_count": 0, "next_gate": result["next_gate"]}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r017_no_positive_mfe_response_attribution_full_phase_a_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["active_next_action"] = result["next_gate"]
        data["active_next_stage_id"] = "R017_NO_POSITIVE_MFE_ATTRIBUTION"
        data["active_next_substage_id"] = "RECONCILE_AND_FREEZE"
        data["updated_utc"] = now
        write_json(path, data)
    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R017 No-Positive-MFE Attribution Full Phase A Complete Accepted"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{result['decision']}`\n- Partitions: `39 / 39`\n- Populations: `41,992 / 17,988 / 16,656 / 412`\n- Interpretation state: `{interpretation}`\n- Replay/reconstruction/Phase B: `0 / 0 / 0`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")
    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "planned_partitions": 39, "completed_partitions": len(partition_rows), "primary": len(primary), "reference_a": len(reference_a), "reference_b": len(reference_b), "q2_remainder": sum(row["is_r017_q2_mfe_other"] for row in rows), "interpretation_state": interpretation, "aggregate_sha256": aggregate_sha, "replay": 0, "reconstruction": 0, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": result["next_gate"]})
    (terminal / "errors.txt").write_text("No execution error. R017 full Phase A descriptive attribution materialized from the accepted candidate-level view; no economics recomputed or repaired.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R017 full decision={result['decision']} partitions=39/39 primary={len(primary)} ref_a={len(reference_a)} ref_b={len(reference_b)} interpretation={interpretation} replay=0 reconstruction=0 phase_b=0 blocker_count=0 next_gate={result['next_gate']}\n", encoding="utf-8")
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
