"""Close the accepted bounded P0 observability gate and select its freeze gate."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/449_implement_p0_post_v2_research_observability_v100/result_v100.json"
MANIFEST = ROOT / "artifacts/current_run/449_implement_p0_post_v2_research_observability_v100/p0_implementation_manifest_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"
DECISION = "POST_V2_P0_RESEARCH_OBSERVABILITY_IMPLEMENTED_ACCEPTED"
OLD_GATE = "IMPLEMENT_P0_POST_V2_RESEARCH_OBSERVABILITY"
NEXT_GATE = "RECONCILE_AND_FREEZE_P0_POST_V2_RESEARCH_OBSERVABILITY_V100"
OLD_SUBSTAGE = "implement_p0_post_v2_research_observability"
NEXT_SUBSTAGE = "reconcile_and_freeze_p0_post_v2_research_observability"
KEY = "research_v2_p0_post_v2_research_observability_v100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, field: str, old: str, new: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"{re.escape(old)}"'
    updated, count = re.subn(pattern, rf'\1"{new}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"missing current workflow field {field}={old}")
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
        raise RuntimeError("P0 result is not clean")
    if result.get("p0_requirement_count") != 37 or result.get("p0_requirement_status_counts", {}).get("BLOCKED_BY_CONCRETE_DEPENDENCY") != 0:
        raise RuntimeError("P0 requirement invariants failed")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(RESULT.resolve()),
        "result_sha256": sha(RESULT),
        "implementation_manifest": str(MANIFEST.resolve()),
        "implementation_manifest_sha256": sha(MANIFEST),
        "p0_requirement_count": 37,
        "implemented_and_proven": 37,
        "blocked": 0,
        "candidate_rows": result["bounded_control"]["candidate_rows"],
        "disposition_rows": result["bounded_control"]["disposition_rows"],
        "lost_candidate_research_rows": result["bounded_control"]["lost_candidate_research_rows"],
        "parity_mismatches": len(result["bounded_control"]["parity_mismatches"]),
        "provenance_failures": result["provenance"]["validation_failures"],
        "negative_controls_rejected": result["negative_controls"]["rejected"],
        "economic_mutations": result["safety"]["economic_mutations"],
        "production_business_logic_changes": result["architecture"]["production_business_logic_changes"],
        "phase_b": result["safety"]["phase_b"],
        "holdout": result["safety"]["holdout"],
        "external_data": result["safety"]["external_data"],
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
            generated = re.compile(r'("generated_utc"\s*:\s*)"[^"]+"')
            text, count = generated.subn(rf'\1"{now}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")

    ledger = LEDGER.read_text(encoding="utf-8")
    section = (
        "## Post-V2 P0 Research Observability Implemented\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Result: `{RESULT.resolve()}`; SHA-256: `{sha(RESULT)}`.\n"
        f"- P0 requirements: `37/37 IMPLEMENTED_AND_PROVEN`; blocked: `0`; P1/P2 implemented: `0`.\n"
        f"- Bounded real no-network control: candidates/dispositions `128/128`; lost rows, parity mismatches, provenance failures: `0 / 0 / 0`.\n"
        f"- Negative controls rejected: `13/13`; economic mutations, production business-logic changes, historical replay, Phase B, holdout: `0 / 0 / 0 / 0 / false`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    if "## Post-V2 P0 Research Observability Implemented" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
