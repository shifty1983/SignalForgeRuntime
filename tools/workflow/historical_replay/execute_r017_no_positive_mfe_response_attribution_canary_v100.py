from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/387_execute_r017_no_positive_mfe_response_attribution_canary_v100"
R015 = ROOT / "artifacts/current_run/381_reconcile_and_freeze_r015_correct_forecast_option_loss_results_v100"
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
    frozen = R015 / "r015_correct_forecast_option_loss_results_frozen_v100.json"
    design_path = DESIGN
    design = json.loads(design_path.read_text(encoding="utf-8"))
    frozen_data = json.loads(frozen.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    required_fields = design["authorities"]["full_fields"]
    candidate_level_sources = []
    for path in sorted(R015.glob("*")):
        if path.suffix.lower() not in {".json", ".jsonl", ".csv", ".parquet"}:
            continue
        if path.name in {frozen.name}:
            continue
        candidate_level_sources.append({"path": str(path), "suffix": path.suffix.lower(), "bytes": path.stat().st_size})

    result = {
        "decision": "R017_NO_POSITIVE_MFE_RESPONSE_AUTHORITY_BLOCKED",
        "next_gate": "RETURN_EXACT_R017_AUTHORITY_GAPS_ONLY",
        "blocker_count": 1,
        "canary": {
            "selected_deterministic_partitions": 0,
            "planned_partitions": 39,
            "primary_rows": 0,
            "positive_mfe_q2_reference_rows": 0,
            "q1_reference_rows": 0,
            "reason": "accepted R015 package does not contain candidate-level rows at the required identity/field grain",
        },
        "authority_gap": {
            "required_fields": required_fields,
            "candidate_level_source_count": 0,
            "aggregate_sources_present": len(candidate_level_sources),
            "aggregate_sources": candidate_level_sources,
            "frozen_summary_counts_available": {"q2": 60392, "q2_no_positive_mfe": 41992, "q2_positive_mfe_terminal_loss": 17988, "q1_profitable": 16656},
            "identity_proof": False,
            "population_binding_executed": False,
            "cannot_prove": ["exact candidate_key identity", "decision_date identity", "system/underlying identity", "row-level band assignment", "row-level duplicate/contamination checks", "row-level normalized metrics"],
        },
        "materialization": {"partition_results": 0, "final_canary_aggregate_present": False, "aggregate_readable": False, "aggregate_provenance_complete": False},
        "determinism": {"row_parity": False, "key_parity": False, "ordering_parity": False, "semantic_hash_parity": False, "reason": "no candidate-level canary rows were authorized for materialization"},
        "execution": {"economic_replay": 0, "forecast_recomputed": 0, "mfe_mae_recomputed": 0, "exact_max_loss_recomputed": 0, "historical_reconstruction": 0, "future_path_reads": 0, "quote_path_reads": 0, "timestamp_inference": 0},
        "provenance": {"design_artifact": str(design_path), "design_sha256": sha256_file(design_path), "r015_frozen_artifact": str(frozen), "r015_frozen_sha256": sha256_file(frozen), "r015_decision": frozen_data["decision"]},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "prior_studies_mutated": False, "production_logic_changed": False, "external_data_access": False},
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = OUT / "r017_no_positive_mfe_response_attribution_canary_result_v100.json"
    result["result_artifact"] = str(result_path)
    write_json(result_path, result)
    result_sha = sha256_file(result_path)

    entry = {"decision": result["decision"], "status": "AUTHORITY_BLOCKED", "result_artifact": str(result_path), "result_sha256": result_sha, "blocker_count": 1, "next_gate": result["next_gate"], "r015_boundary": "R015_CORRECT_FORECAST_OPTION_LOSS_RESULTS_FROZEN_ACCEPTED"}
    for filename in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = WORKFLOW / filename
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        data["r017_no_positive_mfe_response_attribution_canary_v100"] = entry
        data["next_gate"] = result["next_gate"]
        data["active_next_action"] = result["next_gate"]
        data["active_next_stage_id"] = "R017_NO_POSITIVE_MFE_ATTRIBUTION"
        data["active_next_substage_id"] = "AUTHORITY_GAP"
        data["updated_utc"] = now
        write_json(path, data)

    ledger = WORKFLOW / "workflow_ledger.md"
    marker = "## R017 No-Positive-MFE Attribution Canary Authority Blocked"
    text = ledger.read_text(encoding="utf-8")
    if marker not in text:
        ledger.write_text(text + f"\n{marker}\n\nUpdated UTC: `{now}`\n\n- Decision: `{result['decision']}`\n- Candidate-level binding: unavailable in accepted R015 package\n- Frozen summary counts retained: `60,392 / 41,992 / 17,988 / 16,656`\n- Replay/reconstruction/Phase B: `0 / 0 / 0`\n- Next gate: `{result['next_gate']}`\n", encoding="utf-8")

    terminal = ROOT / "artifacts/current_run/terminal_output"
    write_json(terminal / "compact_result.txt", {"is_ready": False, "decision": result["decision"], "blocker_count": 1, "candidate_level_binding": False, "frozen_summary_counts": [60392, 41992, 17988, 16656], "replay": 0, "reconstruction": 0, "phase_b_accessed": 0, "holdout_exposed": False, "next_gate": result["next_gate"]})
    (terminal / "errors.txt").write_text("R017 canary blocked: accepted R015 package has aggregate evidence but no candidate-level rows at the required identity/field grain. No replay or reconstruction executed.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text(f"R017 canary decision={result['decision']} candidate_level_binding=false partitions=0 replay=0 reconstruction=0 phase_b=0 blocker_count=1 next_gate={result['next_gate']}\n", encoding="utf-8")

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
