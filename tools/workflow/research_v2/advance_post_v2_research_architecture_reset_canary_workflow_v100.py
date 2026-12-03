"""Record the accepted post-V2 architecture-reset canary."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ARTIFACT = ROOT / "artifacts/current_run/446_execute_post_v2_research_architecture_reset_canary_v100/result_v100.json"
CANARY = ROOT / "artifacts/current_run/446_execute_post_v2_research_architecture_reset_canary_v100/post_v2_research_architecture_reset_canary_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_CANARY_ACCEPTED"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100"
SUBSTAGE = "reconcile_and_freeze_post_v2_research_architecture_reset_v100"
KEY = "research_v2_post_v2_research_architecture_reset_canary_v100"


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


def append_object(text: str, entry: dict) -> str:
    if f'"{KEY}"' in text:
        raise RuntimeError(f"workflow entry already exists: {KEY}")
    pos = text.rfind("}")
    prefix = text[:pos].rstrip()
    if not prefix.endswith(","):
        prefix += ","
    return prefix + "\n  " + json.dumps(KEY) + ": " + json.dumps(entry, indent=2).replace("\n", "\n  ") + "\n" + text[pos:]


def main() -> int:
    result = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    if result.get("decision") != DECISION or result.get("blocker_count") != 0:
        raise RuntimeError("canary result is not clean and accepted")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(ARTIFACT.resolve()),
        "result_sha256": sha(ARTIFACT),
        "canary_artifact": str(CANARY.resolve()),
        "canary_sha256": sha(CANARY),
        "design_sha256": result["design_sha256"],
        "canonical_entities": result["canonical_entities"],
        "candidate_rows_before_disposition": result["candidate_rows_before_disposition"],
        "candidate_disposition_rows": result["candidate_disposition_rows"],
        "lost_candidate_research_records": result["lost_candidate_research_records"],
        "positive_controls": result["positive_controls"],
        "negative_controls_rejected": result["negative_controls_rejected"],
        "provenance_validation_failures": result["provenance_validation_failures"],
        "production_logic_changes": result["production_logic_changes"],
        "historical_replay": result["historical_replay"],
        "historical_reconstruction": result["historical_reconstruction"],
        "phase_b": result["phase_b"],
        "holdout": result["holdout"],
        "blocker_count": 0,
        "next_gate": NEXT_GATE,
        "updated_utc": now,
    }
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_field_once(text, "active_next_action", "EXECUTE_POST_V2_RESEARCH_ARCHITECTURE_RESET_CANARY_V100", NEXT_GATE)
        text = replace_field_once(text, "active_next_substage_id", "execute_post_v2_research_architecture_reset_canary_v100", SUBSTAGE)
        text = replace_field_once(text, "next_gate", "EXECUTE_POST_V2_RESEARCH_ARCHITECTURE_RESET_CANARY_V100", NEXT_GATE)
        if path is PROVENANCE:
            text = replace_any_field_once(text, "generated_utc", now)
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")

    ledger = LEDGER.read_text(encoding="utf-8")
    section = (
        "## Post-V2 Research Architecture Reset Canary Accepted\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Canary artifact: `{CANARY.resolve()}`\n"
        f"- Canary SHA-256: `{sha(CANARY)}`\n"
        "- Real bounded Construction prefix: `128` unique candidates; dispositions: `128`; lost records: `0`; duplicate dispositions: `0`.\n"
        "- Positive controls: `13 / 13`; negative controls rejected: `12 / 12`; identity/timing/provenance failures: `0 / 0 / 0`.\n"
        "- Layer A execution / persistent Layer B observation: `0 / 0`; production logic changes: `0`.\n"
        "- Historical replay/reconstruction/Phase B/holdout/external data: `0 / 0 / 0 / false / false`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    if "## Post-V2 Research Architecture Reset Canary Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    json.loads(LOCK.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
