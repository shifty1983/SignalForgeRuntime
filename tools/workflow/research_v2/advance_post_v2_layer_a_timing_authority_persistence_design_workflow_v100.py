"""Advance workflow authority after the accepted Layer-A timing design."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/454_design_post_v2_layer_a_timing_authority_persistence_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/454_design_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_design_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"
DECISION = "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100_DESIGNED"
OLD_GATE = "DESIGN_POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100"
NEXT_GATE = "EXECUTE_POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_CANARY_V100"
OLD_SUBSTAGE = "design_layer_a_timing_authority_persistence"
NEXT_SUBSTAGE = "execute_layer_a_timing_authority_persistence_canary"
KEY = "research_v2_layer_a_timing_authority_persistence_design_v100"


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
        raise RuntimeError("Layer-A timing design is not clean")
    if result.get("matrix_requirement_count") != 8 or result.get("unrelated_p1_requirements_included") != 0:
        raise RuntimeError("unexpected Layer-A timing design scope")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "design_artifact": str(DESIGN.resolve()), "design_sha256": sha(DESIGN), "matrix_requirement_keys": result["matrix_requirement_keys"], "matrix_requirement_count": 8, "unrelated_p1_requirements_included": 0, "family_count": result["family_count"], "timing_classes": result["timing_classes"], "economic_semantics_changed": False, "market_state_target_feasibility": "BLOCKED", "layer_b_response_observation": "NOT_READY", "research_execution": 0, "phase_b": 0, "holdout": False, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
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
    section = ("## Post-V2 Layer-A Timing Authority Persistence Designed\n\n" f"- Decision: `{DECISION}`\n" f"- Design artifact: `{DESIGN.resolve()}`; SHA-256: `{sha(DESIGN)}`.\n" "- Exact matrix scope: eight Layer-A timing/authority keys; unrelated P1 requirements: `0`.\n" "- Availability and event timestamps remain distinct; exact taxonomy is the frozen eight-class taxonomy; unknown timing is never eligible.\n" "- Schema is additive timing metadata only; economic/native-grain/identity changes: `false / false / false`.\n" "- Historical replay/reconstruction/backfill/fabrication: `0 / 0 / 0 / 0`; market-state feasibility remains `BLOCKED`; Layer-B response observation remains `NOT_READY`.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    if "## Post-V2 Layer-A Timing Authority Persistence Designed" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
