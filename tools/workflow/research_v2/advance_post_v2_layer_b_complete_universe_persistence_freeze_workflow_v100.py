"""Advance workflow authority after the accepted Layer-B freeze."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/453_reconcile_and_freeze_post_v2_layer_b_complete_universe_persistence_v100/result_v100.json"
FROZEN = ROOT / "artifacts/current_run/453_reconcile_and_freeze_post_v2_layer_b_complete_universe_persistence_v100/post_v2_layer_b_complete_universe_persistence_frozen_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"
DECISION = "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_FROZEN_ACCEPTED"
OLD_GATE = "RECONCILE_AND_FREEZE_POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_V100"
NEXT_GATE = "DESIGN_POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100"
OLD_SUBSTAGE = "reconcile_and_freeze_layer_b_complete_universe_persistence"
NEXT_SUBSTAGE = "design_layer_a_timing_authority_persistence"
KEY = "research_v2_layer_b_complete_universe_persistence_frozen_v100"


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
        raise RuntimeError("Layer-B freeze is not clean")
    if result.get("matrix_counts") != {"P0": 37, "P1": 68, "P2": 30, "P3": 0}:
        raise RuntimeError("unexpected post-freeze matrix counts")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": sha(FROZEN), "exact_requirements": result["exact_requirements"], "source_candidates": 128, "persisted_candidates": 128, "dispositions": 128, "lost": 0, "added": 0, "duplicates": 0, "ambiguous": 0, "field_mismatches": 0, "provenance_failures": 0, "production_parity_mismatches": 0, "p0": 37, "p1_remaining": 68, "p2": 30, "p3": 0, "complete_structure_response_observation": "NOT_READY", "market_state_target_feasibility": "BLOCKED", "next_gate": NEXT_GATE, "phase_b": 0, "holdout": False, "blocker_count": 0, "updated_utc": now}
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
    section = ("## Post-V2 Layer-B Complete-Universe Persistence Frozen Accepted\n\n" f"- Decision: `{DECISION}`\n" f"- Frozen artifact: `{FROZEN.resolve()}`; SHA-256: `{sha(FROZEN)}`.\n" "- Exact requirements closed: `8`; P0/P1/P2/P3 counts: `37 / 68 / 30 / 0`; unrelated P1 work: `0`.\n" "- Candidate/disposition population: `128 / 128 / 128`; lost, added, duplicate, ambiguous, field, provenance, and production parity mismatches: `0`.\n" "- Complete structure description is ready; response observation remains `NOT_READY`; market-state target feasibility remains `BLOCKED` by `availability_timestamp`, `timing_class`.\n" "- Historical replay/reconstruction/backfill/enrichment: `0`; research: `0`; Phase B: `0`; holdout: `false`.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    if "## Post-V2 Layer-B Complete-Universe Persistence Frozen Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
