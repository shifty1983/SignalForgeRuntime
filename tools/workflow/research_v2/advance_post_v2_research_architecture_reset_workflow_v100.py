"""Record the accepted post-V2 architecture-reset design in current workflow state."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ARTIFACT = ROOT / "artifacts/current_run/445_design_post_v2_research_architecture_reset_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/445_design_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_design_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100_DESIGNED"
NEXT_GATE = "EXECUTE_POST_V2_RESEARCH_ARCHITECTURE_RESET_CANARY_V100"
SUBSTAGE = "execute_post_v2_research_architecture_reset_canary_v100"
KEY = "research_v2_post_v2_research_architecture_reset_v100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_field_once(text: str, field: str, old_value: str, new_value: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"{re.escape(old_value)}"'
    updated, count = re.subn(pattern, rf'\1"{new_value}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"expected workflow field not found: {field}={old_value}")
    return updated


def append_object(text: str, entry: dict) -> str:
    if f'"{KEY}"' in text:
        raise RuntimeError(f"workflow entry already exists: {KEY}")
    pos = text.rfind("}")
    if pos < 0:
        raise RuntimeError("workflow JSON closing brace not found")
    prefix = text[:pos].rstrip()
    if not prefix.endswith(","):
        prefix += ","
    return prefix + "\n  " + json.dumps(KEY) + ": " + json.dumps(entry, indent=2).replace("\n", "\n  ") + "\n" + text[pos:]


def main() -> int:
    result = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    if result.get("decision") != DECISION or result.get("blocker_count") != 0:
        raise RuntimeError("design result is not clean and accepted")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(ARTIFACT.resolve()),
        "result_sha256": sha(ARTIFACT),
        "design_artifact": str(DESIGN.resolve()),
        "design_sha256": sha(DESIGN),
        "layers": result["layers"],
        "target_families": result["target_families"],
        "canonical_entities": result["canonical_entities"],
        "production_logic_changes": 0,
        "historical_replay": 0,
        "historical_reconstruction": 0,
        "phase_b": 0,
        "holdout": False,
        "blocker_count": 0,
        "next_gate": NEXT_GATE,
        "updated_utc": now,
    }
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_field_once(text, "active_next_action", "DESIGN_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100", NEXT_GATE)
        text = replace_field_once(text, "active_next_substage_id", "design_post_v2_research_architecture_reset_v100", SUBSTAGE)
        text = replace_field_once(text, "next_gate", "DESIGN_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100", NEXT_GATE)
        if path is PROVENANCE:
            text = replace_field_once(text, "generated_utc", "2026-09-23T19:45:00Z", now)
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")

    ledger = LEDGER.read_text(encoding="utf-8")
    section = (
        "## Post-V2 Research Architecture Reset Designed\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Design artifact: `{DESIGN.resolve()}`\n"
        f"- Design SHA-256: `{sha(DESIGN)}`\n"
        "- Scope: research-only architecture reset; production logic changes `0`.\n"
        "- Layers: `A market-state predictability`, `B complete structure-response observation`, `C conditional structure response`, `D prospective candidate decision quality`, `E post-entry state/management`.\n"
        "- Counterfactual contract: `PROSPECTIVE_COUNTERFACTUAL_STRUCTURE_RESPONSE_V100`; actual executed economics remain separate.\n"
        "- Canonical entities: `15`; target families inventoried: `12`; Wave 0-3 and V2-B/V2-C preserved.\n"
        "- Historical replay/reconstruction/backfill/model fitting/Phase B/holdout/external data: `0 / 0 / 0 / 0 / 0 / false / false`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    if "## Post-V2 Research Architecture Reset Designed" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        key = path.name
        lock["files"][key] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    json.loads(LOCK.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
