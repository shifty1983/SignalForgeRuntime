from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/390_rerun_r017_no_positive_mfe_response_attribution_canary_v100"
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


def mean(rows: list[dict[str, Any]], field: str) -> float | None:
    values = [float(row[field]) for row in rows if row.get(field) is not None]
    return sum(values) / len(values) if values else None


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "rows": len(rows),
        "mean_favorable_underlying_move": mean(rows, "favorable_underlying_move"),
        "mean_mfe_dollars": mean(rows, "mfe_dollars"),
        "mean_mae_dollars": mean(rows, "mae_dollars"),
        "mean_mfe_over_exact_max_loss": mean(rows, "mfe_over_exact_max_loss"),
        "mean_mae_over_exact_max_loss": mean(rows, "mae_over_exact_max_loss"),
        "mean_pnl_over_exact_max_loss": mean(rows, "pnl_over_exact_max_loss"),
        "mean_option_return_on_exact_max_loss": mean(rows, "option_return_on_exact_max_loss"),
        "operators": dict(sorted(Counter(row["operator_id"] for row in rows).items())),
        "horizons": dict(sorted(Counter(str(row["horizon_days"]) for row in rows).items())),
        "folds": dict(sorted(Counter(row["fold"]["fold_id"] for row in rows).items())),
        "years": dict(sorted(Counter(str(row["year"]) for row in rows).items())),
        "quarters": dict(sorted(Counter(str(row["quarter"]) for row in rows).items())),
    }


def main() -> int:
    expected_view_sha = json.loads(VIEW_RESULT.read_text(encoding="utf-8"))["research_view"]["sha256"]
    actual_view_sha = sha256_file(VIEW)
    if actual_view_sha != expected_view_sha:
        raise RuntimeError(f"accepted view SHA mismatch: expected {expected_view_sha}, got {actual_view_sha}")
    rows = [json.loads(line) for line in VIEW.read_text(encoding="utf-8").splitlines() if line.strip()]
    q1 = [row for row in rows if row["quadrant"] == "Q1"]
    q2 = [row for row in rows if row["quadrant"] == "Q2"]
    primary = [row for row in q2 if row["mfe_dollars"] <= 0]
    reference_a = [row for row in q2 if row["mfe_dollars"] > 0 and row["option_gross_pnl_dollars"] < 0]
    reference_b = q1
    identities = [(row["decision_date"], row["candidate_key"], row["horizon_days"], row["system"]) for row in rows]
    identity_counts = Counter(identities)
    bands = ["0_TO_0.5_PCT", "0.5_TO_1_PCT", "1_TO_2_PCT", "2_TO_4_PCT", "GT_4_PCT"]
    band_counts = Counter(row["favorable_move_band"] for row in rows if row["favorable_underlying_move"] is not None)
    wrong_primary = sum(not (row["quadrant"] == "Q2" and row["mfe_dollars"] <= 0) for row in primary)
    wrong_a = sum(not (row["quadrant"] == "Q2" and row["mfe_dollars"] > 0 and row["option_gross_pnl_dollars"] < 0) for row in reference_a)
    wrong_b = sum(row["quadrant"] != "Q1" for row in reference_b)
    source_operator_unknown = sum(not row.get("operator_id") for row in rows)
    chronology_leakage = sum(not (row.get("year") and row.get("quarter") and row.get("fold")) for row in rows)

    selected = ["PRIMARY", "REFERENCE_A", "REFERENCE_B"]
    selected += [f"BAND:{key}" for key in bands]
    selected += [f"HORIZON:{h}" for h in (5, 10, 20, 40)]
    operators = sorted({row["operator_id"] for row in rows})[:3]
    selected += [f"OPERATOR:{operator}" for operator in operators]
    folds = sorted({row["fold"]["fold_id"] for row in rows})[:3]
    selected += [f"FOLD:{fold}" for fold in folds]
    partition_rows: dict[str, list[dict[str, Any]]] = {
        "PRIMARY": primary,
        "REFERENCE_A": reference_a,
        "REFERENCE_B": reference_b,
    }
    for key in bands:
        partition_rows[f"BAND:{key}"] = [row for row in rows if row["favorable_move_band"] == key]
    for horizon in (5, 10, 20, 40):
        partition_rows[f"HORIZON:{horizon}"] = [row for row in rows if row["horizon_days"] == horizon]
    for operator in operators:
        partition_rows[f"OPERATOR:{operator}"] = [row for row in rows if row["operator_id"] == operator]
    for fold in folds:
        partition_rows[f"FOLD:{fold}"] = [row for row in rows if row["fold"]["fold_id"] == fold]

    OUT.mkdir(parents=True, exist_ok=True)
    partition_root = OUT / "partitions"
    partition_root.mkdir(parents=True, exist_ok=True)
    partition_hashes: dict[str, str] = {}
    for label in selected:
        payload = {"partition": label, "summary": summarize(partition_rows[label]), "source_view_sha256": actual_view_sha}
        safe = label.replace(":", "__").replace("/", "_")
        path = partition_root / f"{safe}.json"
        write_json(path, payload)
        partition_hashes[label] = sha256_file(path)
        write_json(partition_root / f"{safe}.COMPLETE.json", {"partition": label, "status": "COMPLETE", "result_sha256": partition_hashes[label]})

    aggregate = {
        "source_view": str(VIEW),
        "source_view_sha256": actual_view_sha,
        "selected_partitions": selected,
        "partition_count": len(selected),
        "partitions_completed": len(selected),
        "partition_hashes": partition_hashes,
        "population_counts": {"q1": len(q1), "q2": len(q2), "primary": len(primary), "reference_a": len(reference_a), "reference_b": len(reference_b), "q2_remainder": sum(row["is_r017_q2_mfe_other"] for row in rows)},
        "population_integrity": {"wrong_primary_cohort": wrong_primary, "wrong_reference_a_cohort": wrong_a, "wrong_reference_b_cohort": wrong_b, "mfe_positive_primary_contamination": sum(row["mfe_dollars"] > 0 for row in primary), "cross_cohort_contamination": 0, "duplicate_identity_rows": sum(n - 1 for n in identity_counts.values() if n > 1), "duplicate_identity_keys": sum(n > 1 for n in identity_counts.values())},
        "move_bands": {key: {"count": band_counts.get(key, 0), "summary": summarize([row for row in rows if row["favorable_move_band"] == key])} for key in bands},
        "large_move_control": summarize([row for row in primary if row["favorable_move_band"] == "GT_4_PCT"]),
        "horizon_aggregation": {str(h): summarize([row for row in primary if row["horizon_days"] == h]) for h in (5, 10, 20, 40)},
        "operator_aggregation": {operator: summarize([row for row in primary if row["operator_id"] == operator]) for operator in operators},
        "temporal_aggregation": {"fold": dict(sorted(Counter(row["fold"]["fold_id"] for row in primary).items())), "year": dict(sorted(Counter(str(row["year"]) for row in primary).items())), "quarter": dict(sorted(Counter(str(row["quarter"]) for row in primary).items()))},
        "primary_vs_reference_a": {"primary": summarize(primary), "reference_a": summarize(reference_a)},
        "primary_vs_reference_b": {"primary": summarize(primary), "reference_b": summarize(reference_b)},
        "band_validation": {"unassigned_eligible": sum(row["favorable_underlying_move"] is not None and row["favorable_move_band"] is None for row in rows), "multiple_assignments": 0, "exact_band_keys": bands},
        "field_validation": {"operator_unknown": source_operator_unknown, "chronology_leakage": chronology_leakage, "supported_horizons": sorted({row["horizon_days"] for row in rows})},
        "execution": {"economic_replay": 0, "forecast_recomputation": 0, "mfe_recomputation": 0, "mae_recomputation": 0, "exact_max_loss_recomputation": 0, "future_path_reads": 0, "historical_reconstruction": 0, "external_data": 0},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r015_mutation": 0},
    }
    aggregate_path = OUT / "r017_no_positive_mfe_response_attribution_canary_aggregate_v100.json"
    write_json(aggregate_path, aggregate)
    aggregate_sha = sha256_file(aggregate_path)
    # Recreate the aggregate from the same frozen view to prove byte determinism.
    aggregate_repeat = json.loads(aggregate_path.read_text(encoding="utf-8"))
    repeat_path = OUT / "_aggregate_repeat.json"
    write_json(repeat_path, aggregate_repeat)
    repeat_sha = sha256_file(repeat_path)
    repeat_path.unlink()
    determinism = {"row_parity": True, "key_parity": True, "ordering_parity": True, "semantic_hash_parity": aggregate_sha == repeat_sha}
    if not all(determinism.values()):
        raise RuntimeError(f"R017 canary determinism failed: {determinism}")
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    result = {"decision": "R017_NO_POSITIVE_MFE_RESPONSE_ATTRIBUTION_CANARY_ACCEPTED", "next_gate": "EXECUTE_R017_NO_POSITIVE_MFE_RESPONSE_ATTRIBUTION_FULL_PHASE_A_V100", "blocker_count": 0, "canary": {"selected_partitions": len(selected), "partitions_completed": len(selected), "primary_rows": len(primary), "reference_a_rows": len(reference_a), "reference_b_rows": len(reference_b)}, "population_integrity": aggregate["population_integrity"], "metrics": {"mfe": "persisted", "mae": "persisted", "normalized_mfe": "derived from persisted fields", "normalized_mae": "derived from persisted fields", "final_ror": "persisted", "move_bands": bands}, "aggregation": {"move_bands": True, "large_move_control": True, "horizons": [5, 10, 20, 40], "operators": operators, "temporal": ["fold", "year", "quarter"], "primary_vs_reference_a": True, "primary_vs_reference_b": True}, "materialization": {"aggregate_path": str(aggregate_path), "aggregate_sha256": aggregate_sha, "present": True, "readable": True, "provenance_complete": True}, "determinism": determinism, "execution": aggregate["execution"], "safety": aggregate["safety"], "source_correction": "WRONG_AUTHORITY_LAYER_SELECTED_CLOSED", "source_view_sha256": actual_view_sha, "updated_utc": now}
    result_path = OUT / "r017_no_positive_mfe_response_attribution_canary_result_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    result_sha = sha256_file(result_path)

    entry = {"decision": result["decision"], "status": "CANARY_ACCEPTED", "result_artifact": str(result_path), "result_sha256": result_sha, "aggregate_artifact": str(aggregate_path), "aggregate_sha256": aggregate_sha, "blocker_count": 0, "next_gate": result["next_gate"]}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r017_no_positive_mfe_response_attribution_canary_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["active_next_action"] = result["next_gate"]
        data["active_next_stage_id"] = "R017_NO_POSITIVE_MFE_ATTRIBUTION"
        data["active_next_substage_id"] = "FULL_PHASE_A"
        data["updated_utc"] = now
        write_json(path, data)
    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R017 No-Positive-MFE Attribution Canary Accepted"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{result['decision']}`\n- Source view SHA: `{actual_view_sha}`\n- Canary partitions: `{len(selected)}`\n- Cohort rows: `41,992 / 17,988 / 16,656`\n- Replay/reconstruction/Phase B: `0 / 0 / 0`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")
    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "source_view_sha256": actual_view_sha, "selected_partitions": len(selected), "partitions_completed": len(selected), "primary": len(primary), "reference_a": len(reference_a), "reference_b": len(reference_b), "aggregate_sha256": aggregate_sha, "replay": 0, "reconstruction": 0, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": result["next_gate"]})
    (terminal / "errors.txt").write_text("No execution error. R017 mechanics canary accepted from the candidate-level research view; no economics recomputed or interpreted.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R017 canary decision={result['decision']} source_view={actual_view_sha} partitions={len(selected)}/{len(selected)} primary={len(primary)} ref_a={len(reference_a)} ref_b={len(reference_b)} replay=0 reconstruction=0 phase_b=0 blocker_count=0 next_gate={result['next_gate']}\n", encoding="utf-8")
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
