"""Record the frozen post-V2 research architecture and next dependency gate."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ARTIFACT = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/result_v100.json"
FROZEN = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_FROZEN_ACCEPTED"
NEXT_GATE = "BUILD_RESEARCH_V2_DATA_GAP_MATRIX_V100"
SUBSTAGE = "build_research_v2_data_gap_matrix_v100"
KEY = "research_v2_post_v2_research_architecture_reset_frozen_v100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_field_once(text: str, field: str, old_value: str, new_value: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"{re.escape(old_value)}"'
    updated, count = re.subn(pattern, rf'\1"{new_value}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"expected workflow field not found: {field}={old_value}")
    return updated


def replace_any_field_once(text: str, field: str, new_value: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"[^"]+"'
    updated, count = re.subn(pattern, rf'\1"{new_value}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"expected workflow field not found: {field}")
    return updated


def append_object(text: str, entry: dict, key: str) -> str:
    if f'"{key}"' in text:
        raise RuntimeError(f"workflow entry already exists: {key}")
    pos = text.rfind("}")
    prefix = text[:pos].rstrip()
    if not prefix.endswith(","):
        prefix += ","
    return prefix + "\n  " + json.dumps(key) + ": " + json.dumps(entry, indent=2).replace("\n", "\n  ") + "\n" + text[pos:]


def main() -> int:
    result = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    if result.get("decision") != DECISION or result.get("blocker_count") != 0:
        raise RuntimeError("freeze result is not clean and accepted")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(ARTIFACT.resolve()),
        "result_sha256": sha(ARTIFACT),
        "frozen_artifact": str(FROZEN.resolve()),
        "frozen_sha256": sha(FROZEN),
        "design_sha256": result["design_sha256"],
        "canary_sha256": result["canary_sha256"],
        "layer_count": result["layer_count"],
        "canonical_entity_count": result["canonical_entity_count"],
        "candidate_rows": result["candidate_rows"],
        "candidate_dispositions": result["candidate_dispositions"],
        "lost_candidate_research_rows": result["lost_candidate_research_rows"],
        "identity_collisions": result["identity_collisions"],
        "ambiguous_identities": result["ambiguous_identities"],
        "fuzzy_identity_requirements": result["fuzzy_identity_requirements"],
        "many_to_many_ambiguity": result["many_to_many_ambiguity"],
        "positive_controls": result["positive_controls"],
        "negative_controls_rejected": result["negative_controls_rejected"],
        "provenance_validation_failures": result["provenance_validation_failures"],
        "timing_role_violations": result["timing_role_violations"],
        "production_logic_changes": result["production_logic_changes"],
        "economic_mutations": result["economic_mutations"],
        "historical_replay": result["historical_replay"],
        "historical_reconstruction": result["historical_reconstruction"],
        "phase_b": result["phase_b"],
        "holdout": result["holdout"],
        "external_data": result["external_data"],
        "blocker_count": 0,
        "next_gate": NEXT_GATE,
        "updated_utc": now,
    }
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_field_once(text, "active_next_action", "RECONCILE_AND_FREEZE_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100", NEXT_GATE)
        text = replace_field_once(text, "active_next_substage_id", "reconcile_and_freeze_post_v2_research_architecture_reset_v100", SUBSTAGE)
        text = replace_field_once(text, "next_gate", "RECONCILE_AND_FREEZE_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100", NEXT_GATE)
        if path is PROVENANCE:
            text = replace_any_field_once(text, "generated_utc", now)
        text = append_object(text, entry, KEY)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")

    ledger = LEDGER.read_text(encoding="utf-8")
    section = (
        "## Post-V2 Research Architecture Reset Frozen\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Frozen artifact: `{FROZEN.resolve()}`\n"
        f"- Frozen SHA-256: `{sha(FROZEN)}`\n"
        "- Five layers and 15 canonical entities frozen; exact identities/cardinalities preserved.\n"
        "- Hard invariant: `SELECTION_MUST_NOT_ERASE_RESEARCH_ALTERNATIVES`; canary candidate/disposition rows `128 / 128`; lost rows `0`.\n"
        "- Actual-vs-counterfactual separation, Wave 3 provenance reuse, timing/role contracts, exact-risk reuse, and stop rules frozen.\n"
        "- Production logic/economic mutation/historical replay/reconstruction/Phase B/holdout/external data: `0 / 0 / 0 / 0 / 0 / false / false`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    if "## Post-V2 Research Architecture Reset Frozen" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    json.loads(LOCK.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
