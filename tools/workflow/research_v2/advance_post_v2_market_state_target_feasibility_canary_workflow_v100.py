"""Advance workflow authority after the accepted target feasibility canary."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/458_execute_post_v2_market_state_target_feasibility_canary_v100/result_v100.json"
EVIDENCE = ROOT / "artifacts/current_run/458_execute_post_v2_market_state_target_feasibility_canary_v100/target_materialization_canary_evidence_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CANARY_ACCEPTED"
OLD_GATE = "EXECUTE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CANARY_V100"
NEXT_GATE = "EXECUTE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_V100"
OLD_SUBSTAGE = "execute_market_state_target_feasibility_canary"
NEXT_SUBSTAGE = "execute_market_state_target_feasibility_full_phase_a"
KEY = "research_v2_market_state_target_feasibility_canary_v100"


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
    if result.get("decision") != DECISION or result.get("blocker_count") != 0 or not result.get("is_ready"):
        raise RuntimeError("target feasibility canary is not accepted")
    if result["target_inventory"] != {"authorized": 12, "accounted": 12, "unrecognized": 0, "duplicate_ids": 0, "undefined_ids": 0}:
        raise RuntimeError("target inventory integrity mismatch")
    if result["positive_controls"] != {"expected": 5, "passed": 5, "fixture_only": 2} or result["negative_controls"] != {"expected": 14, "rejected": 14}:
        raise RuntimeError("canary controls are incomplete")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(RESULT.resolve()),
        "result_sha256": sha(RESULT),
        "evidence_artifact": str(EVIDENCE.resolve()),
        "evidence_sha256": sha(EVIDENCE),
        "target_inventory": "12/12 accounted",
        "source_rows": 20,
        "target_identities": 140,
        "unsupported_prospective_rows": 100,
        "positive_controls": "5/5",
        "negative_controls": "14/14 rejected",
        "feasibility_classes": {"FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR": 7, "PROSPECTIVE_ONLY": 5},
        "performance_scoring": 0,
        "model_fitting": 0,
        "option_outcome_reads": 0,
        "layer_b_response_reads": 0,
        "phase_b": 0,
        "holdout": False,
        "production_mutations": 0,
        "economic_mutations": 0,
        "next_gate": NEXT_GATE,
        "blocker_count": 0,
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
    section = (
        "## Post-V2 Market-State Target Feasibility Canary Accepted\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Evidence artifact: `{EVIDENCE.resolve()}`; SHA-256: `{sha(EVIDENCE)}`.\n"
        "- Target inventory: `12/12`; bounded sample: `2` symbols, `2` dates, `5` horizons, `20` underlying source rows, `140` target identities.\n"
        "- Historical values for five prospective-only targets: `0`; unsupported dispositions: `100`; positive controls `5/5`; negative controls `14/14 rejected`.\n"
        "- Identity, interval, formula, timing/leakage, provenance, and deterministic replay violations: `0`; performance scoring `0`; model fitting `0`.\n"
        "- Layer-B structure persistence remains `READY`; response observation remains `NOT_READY`; Phase B `0`; holdout `false`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Market-State Target Feasibility Canary Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())
