"""Advance workflow after exact target-path authority reconciliation."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/460_return_exact_post_v2_market_state_target_feasibility_full_phase_a_blockers_only_v100/result_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_MARKET_STATE_TARGET_PATH_AUTHORITY_HISTORICALLY_UNAVAILABLE_ACCEPTED"
OLD_GATE = "EXECUTE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_V100"
NEXT_GATE = "REPAIR_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CLASSIFICATION_AND_RESUME_FULL_PHASE_A_V100"
OLD_SUBSTAGE = "execute_market_state_target_feasibility_full_phase_a"
NEXT_SUBSTAGE = "repair_market_state_target_feasibility_classification"
KEY = "research_v2_market_state_target_path_authority_unavailable_v100"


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
        raise RuntimeError("target-path authority reconciliation is not accepted")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "affected_targets": ["UNDERLYING_REALIZED_RANGE", "UNDERLYING_PATH_ASYMMETRY"], "high_low_path_authority": "NOT_AVAILABLE", "excursion_path_authority": "NOT_AVAILABLE", "historically_blocked": 2, "historically_evaluable": 5, "prospective_only": 5, "proxy_substitution": 0, "formula_substitution": 0, "historical_fabrication": 0, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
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
    section = ("## Post-V2 Market-State Target Path Authority Historically Unavailable Accepted\n\n" f"- Decision: `{DECISION}`\n" f"- Result artifact: `{RESULT.resolve()}`; SHA-256: `{sha(RESULT)}`.\n" "- Affected targets: `UNDERLYING_REALIZED_RANGE` and `UNDERLYING_PATH_ASYMMETRY`; exact high/low and upside/downside path authority is unavailable.\n" "- Reclassified as `NOT_FEASIBLE_WITH_CURRENT_AUTHORITY`; remaining historically evaluable targets: `5`; prospective-only targets: `5`; full Phase A may resume after classification repair.\n" "- Source/formula substitution `0`; historical fabrication `0`; option-outcome/Layer-B response reads `0`; Phase B `0`; holdout `false`.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Market-State Target Path Authority Historically Unavailable Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())
