"""Advance workflow authority after accepted P0 observability freeze."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/450_reconcile_and_freeze_p0_post_v2_research_observability_v100/result_v100.json"
FROZEN = ROOT / "artifacts/current_run/450_reconcile_and_freeze_p0_post_v2_research_observability_v100/p0_post_v2_research_observability_frozen_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"
DECISION = "POST_V2_P0_RESEARCH_OBSERVABILITY_FROZEN_ACCEPTED"
OLD_GATE = "RECONCILE_AND_FREEZE_P0_POST_V2_RESEARCH_OBSERVABILITY_V100"
NEXT_GATE = "DESIGN_POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_V100"
OLD_SUBSTAGE = "reconcile_and_freeze_p0_post_v2_research_observability"
NEXT_STAGE = "research_v2_layer_b_complete_universe_persistence_v100"
NEXT_SUBSTAGE = "design_layer_b_complete_universe_persistence"
KEY = "research_v2_p0_post_v2_research_observability_frozen_v100"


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
        raise RuntimeError("P0 freeze result is not clean")
    if result.get("p0_matrix_rows") != 37 or result.get("p0_frozen_rows") != 37:
        raise RuntimeError("P0 freeze row count mismatch")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(RESULT.resolve()),
        "result_sha256": sha(RESULT),
        "frozen_artifact": str(FROZEN.resolve()),
        "frozen_sha256": sha(FROZEN),
        "p0_matrix_rows": 37,
        "p0_frozen_rows": 37,
        "candidate_rows": 128,
        "disposition_rows": 128,
        "lost_candidate_research_rows": 0,
        "identity_collisions": 0,
        "ambiguous_identities": 0,
        "timing_fabrication": 0,
        "provenance_failures": 0,
        "role_ambiguity": 0,
        "production_parity_mismatches": 0,
        "p1_implemented": 0,
        "p2_implemented": 0,
        "p3_implemented": 0,
        "market_state_target_feasibility": "BLOCKED",
        "complete_universe_persistence": "PARTIAL",
        "research_not_started": True,
        "phase_b": 0,
        "holdout": False,
        "blocker_count": 0,
        "next_gate": NEXT_GATE,
        "updated_utc": now,
    }
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_once(text, "active_next_action", OLD_GATE, NEXT_GATE)
        text = replace_once(text, "active_next_stage_id", "research_v2_c_conditional_monetization_v100", NEXT_STAGE)
        text = replace_once(text, "active_next_substage_id", OLD_SUBSTAGE, NEXT_SUBSTAGE)
        text = replace_once(text, "next_gate", OLD_GATE, NEXT_GATE)
        if path is PROVENANCE:
            pattern = r'("generated_utc"\s*:\s*)"[^"]+"'
            text, count = re.subn(pattern, rf'\1"{now}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    section = (
        "## Post-V2 P0 Research Observability Frozen\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Frozen artifact: `{FROZEN.resolve()}`; SHA-256: `{sha(FROZEN)}`.\n"
        "- P0 closure: `37/37`; candidate/disposition `128/128`; lost rows, identity collisions, provenance failures, parity mismatches: `0 / 0 / 0 / 0`.\n"
        "- P1/P2/P3 implemented: `0 / 0 / 0`; research remains not started; Phase B `0`; holdout `false`.\n"
        "- Market-state target feasibility: `BLOCKED` by `availability_timestamp`, `timing_class`; complete-universe persistence: `PARTIAL`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    if "## Post-V2 P0 Research Observability Frozen" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
