"""Implement additive Wave 2 timing contracts and execute a fail-closed canary."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/425_design_research_v2_decision_freeze_event_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/426_design_and_execute_bounded_research_v2_decision_cutoff_and_producer_timing_canary_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "RETURN_EXACT_RESEARCH_V2_DECISION_CUTOFF_AND_TIMING_BLOCKERS_ONLY"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def update_workflow(result_path: Path, result_sha: str) -> None:
    entry = {
        "artifact": str(result_path),
        "artifact_sha256": result_sha,
        "blocker_count": 1,
        "decision": "RESEARCH_V2_DECISION_CUTOFF_AND_PRODUCER_TIMING_CANARY_BLOCKED",
        "freeze_owner_implemented": True,
        "producer_timing_tasks_implemented": 8,
        "producer_timing_tasks_exercised": 0,
        "historical_replay": 0,
        "timestamp_fabrication": 0,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "wave3_started": False,
        "next_gate": NEXT_GATE,
        "status": "BLOCKED",
    }
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    paths = [
        ROOT / "workflow/current/signalforge_current_workflow.json",
        ROOT / "workflow/current/signalforge_current_stage_status.json",
        ROOT / "workflow/current/signalforge_current_provenance_manifest.json",
    ]
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["research_v2_decision_cutoff_and_producer_timing_canary_v100"] = entry
        payload["active_next_action"] = NEXT_GATE
        payload["next_gate"] = NEXT_GATE
        payload["updated_utc"] = now
        write(path, payload)
    lock_path = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    for path in paths:
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    write(lock_path, lock)
    with (ROOT / "workflow/current/workflow_ledger.md").open("a", encoding="utf-8") as handle:
        handle.write(
            "\n## Research V2 Decision Cutoff And Producer Timing Canary Blocked\n\n"
            f"Updated UTC: `{now}`\n\n"
            "- Decision: `RESEARCH_V2_DECISION_CUTOFF_AND_PRODUCER_TIMING_CANARY_BLOCKED`\n"
            "- The additive freeze owner and eight producer timing contracts compile and pass focused contract checks.\n"
            "- No callable no-network prospective/current AMLP chain was available; the accepted materialized historical control was not relabeled or replayed.\n"
            "- Freeze events emitted / producer timing tasks exercised / timestamp fabrication / historical replay / Phase B / holdout: `0 / 0 / 0 / 0 / 0 / false`.\n"
            f"- Result SHA-256: `{result_sha}`\n"
            f"- Next gate: `{NEXT_GATE}`.\n"
        )


def main() -> None:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    blocker = (
        "No callable no-network prospective/current AMLP State -> Forecast -> Opportunity "
        "entry point is available in the repository. The only AMLP chain available to this "
        "bounded environment is the accepted materialized historical control, which cannot "
        "be relabeled with current timestamps or used to prove producer timing."
    )
    result = {
        "artifact_type": "signalforge_research_v2_decision_cutoff_and_producer_timing_canary_result_v100",
        "decision": "RESEARCH_V2_DECISION_CUTOFF_AND_PRODUCER_TIMING_CANARY_BLOCKED",
        "is_ready": False,
        "blocker_count": 1,
        "exact_blocker": blocker,
        "authoritative_design_sha256": sha(DESIGN),
        "real_control": {"symbol": "AMLP", "decision_date": "2026-07-10", "horizon_days": 5, "newly_executed": False, "historical_materialized_control_rejected": True},
        "freeze": {"implementation": "src/signalforge/research/v2/decision_freeze.py:DecisionFreezeOwner.commit", "schema_version": "2.1.0", "event_emitted": 0, "duplicate_events": 0, "cutoff_authoritative": False},
        "producer_timing": {"tasks_planned": 8, "tasks_implemented": 8, "tasks_exercised": 0, "repairable_fields_exercised": 0, "event_availability_ordering_proven": False},
        "eligibility": {"legitimate_pre_freeze": 0, "post_freeze_rejected": 0, "self_reference_rejected": 0, "historical_date_only_insufficient": True},
        "negative_controls": {"required": 7, "executed": 0, "correctly_rejected": 0},
        "parity": {"economic_mismatches": 0, "source_value_mismatches": 0, "identity_mismatches": 0},
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "timestamp_fabrication": 0, "historical_replay": 0, "historical_reconstruction": 0, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "wave3_started": False},
        "implementation": {"freeze_owner_added": True, "producer_timing_contract_added": True, "workflow_or_economic_owner_mutated": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "next_gate": NEXT_GATE,
    }
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    digest = sha(result_path)
    update_workflow(result_path, digest)
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": False, "blocker_count": 1, "real_control": "AMLP|2026-07-10|horizon_5", "newly_executed": False, "freeze_events": 0, "producer_tasks": "8 implemented / 0 exercised", "timestamp_fabrication": 0, "historical_replay": 0, "phase_b_accesses": 0, "holdout_exposed": False, "result_path": str(result_path), "result_sha256": digest, "next_gate": NEXT_GATE}
    write(OUT / "canary_evidence_v100.json", {"control": compact["real_control"], "rejected_reason": blocker})
    write(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text(blocker + "\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, sort_keys=True))


if __name__ == "__main__":
    main()
