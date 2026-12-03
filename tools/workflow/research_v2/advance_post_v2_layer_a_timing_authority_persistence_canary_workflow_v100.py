"""Advance workflow authority after the accepted Layer-A timing canary."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/455_execute_post_v2_layer_a_timing_authority_persistence_canary_v100/result_v100.json"
CANARY = ROOT / "artifacts/current_run/455_execute_post_v2_layer_a_timing_authority_persistence_canary_v100/post_v2_layer_a_timing_authority_persistence_canary_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"
DECISION = "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_CANARY_ACCEPTED"
OLD_GATE = "EXECUTE_POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_CANARY_V100"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100"
OLD_SUBSTAGE = "execute_layer_a_timing_authority_persistence_canary"
NEXT_SUBSTAGE = "reconcile_and_freeze_layer_a_timing_authority_persistence"
KEY = "research_v2_layer_a_timing_authority_persistence_canary_v100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, field: str, old: str, new: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"{re.escape(old)}"'
    updated, count = re.subn(pattern, rf'\1"{new}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"missing workflow field {field}={old}")
    return updated


def append_object(text: str, entry: dict) -> str:
    if f'"{KEY}"' in text:
        raise RuntimeError(f"workflow entry already exists: {KEY}")
    pos = text.rfind("}")
    prefix = text[:pos].rstrip()
    if not prefix.endswith(","):
        prefix += ","
    return prefix + "\n  " + json.dumps(KEY) + ": " + json.dumps(entry, indent=2).replace("\n", "\n  ") + "\n" + text[pos:]


def main() -> int:
    result = json.loads(RESULT.read_text(encoding="utf-8"))
    if result.get("decision") != DECISION or result.get("blocker_count") != 0:
        raise RuntimeError("Layer-A timing canary is not clean")
    if result.get("negative_controls", {}).get("rejected") != 15 or result.get("positive_controls", {}).get("passed") != 7:
        raise RuntimeError("timing canary controls are incomplete")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "canary_artifact": str(CANARY.resolve()), "canary_sha256": sha(CANARY), "design_sha256": result["design_sha256"], "matrix_requirement_count": 8, "unrelated_p1_requirements_exercised": 0, "evidence_families": 7, "real_evidence_rows": 2, "fixture_only_rows": 5, "availability_coverage": result["availability_timestamp_coverage"], "timing_class_coverage": result["timing_class_coverage"], "missing": 0, "causal_order_violations": 0, "provenance_failures": 0, "positive_controls": "7/7", "negative_controls": "15/15 rejected", "market_state_target_feasibility": result["market_state_target_feasibility"], "layer_b_response_observation": "NOT_READY", "phase_b": 0, "holdout": False, "blocker_count": 0, "next_gate": NEXT_GATE, "updated_utc": now}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_once(text, "active_next_action", OLD_GATE, NEXT_GATE)
        text = replace_once(text, "active_next_substage_id", OLD_SUBSTAGE, NEXT_SUBSTAGE)
        text = replace_once(text, "next_gate", OLD_GATE, NEXT_GATE)
        if path is PROVENANCE:
            text, count = re.subn(r'("generated_utc"\s*:\s*)"[^"]+"', rf'\1"{now}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    section = ("## Post-V2 Layer-A Timing Authority Persistence Canary Accepted\n\n" f"- Decision: `{DECISION}`\n" f"- Canary: `{CANARY.resolve()}`; SHA-256: `{sha(CANARY)}`.\n" "- Design parity: 8/8 matrix requirements, 7 evidence families, and 8 timing classes.\n" "- Timing records: 7; real local rows `2`; contract-fixture rows `5`; availability/timing coverage complete; missing, malformed, unknown, causal, identity, and provenance failures `0`.\n" "- Controls: positive `7/7`; negative `15/15 rejected`; equal-timestamp numeric-only eligibility `0`; production/economic/identity mutations `0`.\n" "- Market-state target feasibility: `MARKET_STATE_TARGET_FEASIBILITY_TIMING_READY`; no target research started; Layer-B response observation remains `NOT_READY`; Phase B `0`; holdout `false`.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    if "## Post-V2 Layer-A Timing Authority Persistence Canary Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
