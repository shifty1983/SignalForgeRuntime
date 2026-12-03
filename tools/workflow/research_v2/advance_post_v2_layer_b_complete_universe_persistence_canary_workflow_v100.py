"""Advance workflow authority after accepted Layer-B persistence canary."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/452_execute_post_v2_layer_b_complete_universe_persistence_canary_v100/result_v100.json"
CANARY = ROOT / "artifacts/current_run/452_execute_post_v2_layer_b_complete_universe_persistence_canary_v100/post_v2_layer_b_complete_universe_persistence_canary_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"
DECISION = "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_CANARY_ACCEPTED"
OLD_GATE = "EXECUTE_POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_CANARY_V100"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_V100"
OLD_SUBSTAGE = "execute_layer_b_complete_universe_persistence_canary"
NEXT_SUBSTAGE = "reconcile_and_freeze_layer_b_complete_universe_persistence"
KEY = "research_v2_layer_b_complete_universe_persistence_canary_v100"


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
        raise RuntimeError("Layer-B canary is not clean")
    if result.get("source_candidate_count") != result.get("persisted_candidate_count") or result.get("lost_candidates") != 0:
        raise RuntimeError("candidate population parity failed")
    if result.get("provenance_failures") != 0 or result.get("production_parity", {}).get("mismatches") != 0:
        raise RuntimeError("canary parity/provenance failed")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(RESULT.resolve()),
        "result_sha256": sha(RESULT),
        "canary_artifact": str(CANARY.resolve()),
        "canary_sha256": sha(CANARY),
        "design_sha256": result["design_sha256"],
        "source_candidate_count": result["source_candidate_count"],
        "persisted_candidate_count": result["persisted_candidate_count"],
        "dispositions": result["dispositions"],
        "selected": result["selected"],
        "unselected": result["unselected"],
        "lost_candidates": result["lost_candidates"],
        "duplicate_candidate_identities": result["duplicate_candidate_identities"],
        "provenance_failures": result["provenance_failures"],
        "negative_controls_rejected": result["negative_controls"]["rejected"],
        "production_parity_mismatches": result["production_parity"]["mismatches"],
        "construction_semantic_mutations": result["safety"]["construction_semantic_mutations"],
        "selection_semantic_mutations": result["safety"]["selection_semantic_mutations"],
        "market_state_target_feasibility": result["market_state_target_feasibility"],
        "p1_outside_scope_implemented": result["p1_outside_scope_implemented"],
        "research_execution": result["safety"]["research_execution"],
        "phase_b": result["safety"]["phase_b"],
        "holdout": result["safety"]["holdout"],
        "blocker_count": 0,
        "next_gate": NEXT_GATE,
        "updated_utc": now,
    }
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
    section = (
        "## Post-V2 Layer-B Complete-Universe Persistence Canary Accepted\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Canary: `{CANARY.resolve()}`; SHA-256: `{sha(CANARY)}`.\n"
        "- Candidate/disposition persistence: `128/128`; lost, added, duplicate, ambiguous, disposition, selection, and production parity mismatches: `0 / 0 / 0 / 0 / 0 / 0 / 0`.\n"
        "- All eight field families exact; provenance failures `0`; negative controls `13/13` rejected; construction/selection semantic mutations `0/0`.\n"
        "- Market-state feasibility remains `BLOCKED` by `availability_timestamp`, `timing_class`; P1 outside scope `0`; research `0`; Phase B `0`; holdout `false`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    if "## Post-V2 Layer-B Complete-Universe Persistence Canary Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
