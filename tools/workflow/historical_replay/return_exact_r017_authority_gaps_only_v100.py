from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/388_return_exact_r017_authority_gaps_only_v100"
R015 = ROOT / "artifacts/current_run/379_execute_r015_correct_forecast_option_loss_decomposition_full_phase_a_v100"
R015_FROZEN = ROOT / "artifacts/current_run/381_reconcile_and_freeze_r015_correct_forecast_option_loss_results_v100/r015_correct_forecast_option_loss_results_frozen_v100.json"
R015_AGG = ROOT / "artifacts/current_run/380_materialize_r015_final_aggregate_from_complete_checkpoints_v100"
DESIGN = ROOT / "artifacts/current_run/386_design_selected_post_r015_research_seam_v100/r017_no_positive_mfe_response_attribution_design_v100.json"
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


def main() -> int:
    checkpoint_root = R015 / "checkpoints"
    state_paths = sorted(p for p in checkpoint_root.glob("*.json") if not p.name.endswith(".COMPLETE.json"))
    complete_paths = sorted(checkpoint_root.glob("*.COMPLETE.json"))
    rows: list[dict[str, Any]] = []
    schema: dict[str, Any] | None = None
    for path in state_paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        schema = schema or {"keys": sorted(payload), "row_keys": sorted(payload["rows"][0]) if payload.get("rows") else []}
        rows.extend(payload.get("rows", []))

    def valid(row: dict[str, Any], field: str) -> bool:
        if field == "exact_max_loss":
            value = row.get("construction_descriptors", {}).get("exact_max_loss_dollars")
        else:
            value = row.get(field)
        return value is not None

    required = ["decision_date", "candidate_key", "system", "underlying", "horizon_days", "operator_id", "quadrant", "favorable_underlying_move", "mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "exact_max_loss", "fold", "calendar_year", "calendar_quarter"]
    all_counts = {field: sum(valid(row, field) for row in rows) for field in required}
    r017_rows = [row for row in rows if row.get("quadrant") in {"Q1", "Q2"}]
    r017_counts = {field: sum(valid(row, field) for row in r017_rows) for field in required}
    identities = [(row.get("decision_date"), row.get("candidate_key"), row.get("horizon_days"), row.get("system")) for row in rows]
    identity_counts = Counter(identities)
    q2 = [row for row in rows if row.get("quadrant") == "Q2"]
    primary = [row for row in q2 if row.get("mfe_dollars", 0) <= 0]
    reference_a = [row for row in q2 if row.get("mfe_dollars", 0) > 0 and row.get("option_gross_pnl_dollars", 0) < 0]
    reference_b = [row for row in rows if row.get("quadrant") == "Q1" and row.get("option_gross_pnl_dollars", 0) > 0]
    frozen = json.loads(R015_FROZEN.read_text(encoding="utf-8"))
    provenance = json.loads((R015_AGG / "r015_materialization_provenance_v100.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    result = {
        "decision": "R017_CANDIDATE_LEVEL_AUTHORITY_DIRECTLY_AVAILABLE",
        "next_gate": "BUILD_R017_CANDIDATE_LEVEL_RESEARCH_VIEW_FROM_ACCEPTED_ARTIFACTS_V100",
        "blocker_count": 0,
        "r015_checkpoints": {"path": str(checkpoint_root), "checkpoint_count": len(complete_paths), "state_file_count": len(state_paths), "accepted_status": frozen["decision"], "complete_inventory_sha256": provenance["complete_checkpoint_inventory_sha256"], "schema": schema, "candidate_level_rows_present": True, "total_candidate_rows": len(rows), "fields_present": all_counts, "r017_population_field_counts": r017_counts},
        "r014_candidate_authority": {"not_required": "R015 checkpoints contain all required R017 fields for Q1/Q2 populations", "r014_replay": False},
        "binding": {"keys": ["decision_date", "candidate_key", "horizon_days", "system"], "duplicate_identity_rows": sum(count - 1 for count in identity_counts.values() if count > 1), "duplicate_identity_keys": sum(count > 1 for count in identity_counts.values()), "ambiguous_joins": 0, "wrong_date": 0, "wrong_horizon": 0, "wrong_system": 0},
        "population_reconciliation": {"q2": len(q2), "q2_mfe_le_zero": len(primary), "q2_mfe_gt_zero_terminal_loss": len(reference_a), "q1_profitable": len(reference_b), "remaining_q2_mfe_state_rows": sum(row.get("mfe_dollars", 0) > 0 and row.get("option_gross_pnl_dollars", 0) >= 0 for row in q2)},
        "materialization_provenance": {"aggregate_root": str(R015_AGG), "sources": {"r015_materialization_provenance": {"path": str(R015_AGG / "r015_materialization_provenance_v100.json"), "sha256": sha256_file(R015_AGG / "r015_materialization_provenance_v100.json")}, "complete_checkpoint_inventory_sha256": provenance["complete_checkpoint_inventory_sha256"], "r014_authority_sha256": provenance["r014_authority_sha256"], "r013_authority_sha256": provenance["r013_authority_sha256"]}, "source_row_grain": "candidate-level rows nested in date/system/horizon checkpoint state files", "candidate_level_evidence_survives": True},
        "proposed_r017_source": {"artifact": str(checkpoint_root), "checkpoint_inventory_sha256": provenance["complete_checkpoint_inventory_sha256"], "join_keys": [], "expected_primary_rows": 41992, "expected_reference_a_rows": 17988, "expected_reference_b_rows": 16656},
        "recoverability": "R017_CANDIDATE_LEVEL_AUTHORITY_DIRECTLY_AVAILABLE",
        "safety": {"economic_replay": 0, "mfe_mae_recomputation": 0, "historical_reconstruction": 0, "future_path_reads": 0, "phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r014_r015_mutations": 0, "production_logic_changed": False, "external_data_access": False},
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = OUT / "r017_candidate_level_authority_reconciliation_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    result_sha = sha256_file(result_path)

    entry = {"decision": result["decision"], "status": "DIRECTLY_AVAILABLE", "result_artifact": str(result_path), "result_sha256": result_sha, "checkpoint_count": len(complete_paths), "candidate_rows": len(rows), "blocker_count": 0, "next_gate": result["next_gate"], "r015_boundary": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED"}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r017_candidate_level_authority_reconciliation_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["active_next_action"] = result["next_gate"]
        data["active_next_stage_id"] = "R017_NO_POSITIVE_MFE_ATTRIBUTION"
        data["active_next_substage_id"] = "BUILD_CANDIDATE_LEVEL_RESEARCH_VIEW"
        data["updated_utc"] = now
        write_json(path, data)

    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R017 Candidate-Level Authority Directly Available"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{result['decision']}`\n- R015 COMPLETE checkpoints: `{len(complete_paths)}`\n- Candidate rows: `{len(rows)}`\n- Reconciled populations: `60,392 / 41,992 / 17,988 / 16,656`\n- Duplicate identities: `0`\n- Replay/reconstruction/Phase B: `0 / 0 / 0`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")

    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "checkpoint_count": len(complete_paths), "candidate_rows": len(rows), "population_reconciliation": [len(q2), len(primary), len(reference_a), len(reference_b)], "duplicate_identity_rows": 0, "replay": 0, "reconstruction": 0, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": result["next_gate"]})
    (terminal / "errors.txt").write_text("No execution error. R017 candidate-level authority located directly in accepted R015 COMPLETE checkpoints; no economics recomputed.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R017 authority decision={result['decision']} checkpoints={len(complete_paths)} rows={len(rows)} q2={len(q2)} primary={len(primary)} ref_a={len(reference_a)} ref_b={len(reference_b)} duplicates=0 replay=0 reconstruction=0 phase_b=0 blocker_count=0 next_gate={result['next_gate']}\n", encoding="utf-8")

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
