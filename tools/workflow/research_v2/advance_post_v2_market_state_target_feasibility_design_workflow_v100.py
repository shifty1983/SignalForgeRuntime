"""Advance workflow authority after the accepted market-state target design."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/post_v2_market_state_target_feasibility_design_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_V100_DESIGNED"
OLD_GATE = "DESIGN_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_V100"
NEXT_GATE = "EXECUTE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CANARY_V100"
OLD_SUBSTAGE = "design_market_state_target_feasibility"
NEXT_SUBSTAGE = "execute_market_state_target_feasibility_canary"
KEY = "research_v2_market_state_target_feasibility_design_v100"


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
        raise RuntimeError("market-state target feasibility design is not clean")
    if result.get("authorized_target_count") != 12 or result.get("feasible_with_bounded_persistence_repair") != 7 or result.get("prospective_only") != 5:
        raise RuntimeError("unexpected target feasibility counts")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(RESULT.resolve()),
        "result_sha256": sha(RESULT),
        "design_artifact": str(DESIGN.resolve()),
        "design_sha256": sha(DESIGN),
        "authorized_target_count": 12,
        "feasible_with_bounded_persistence_repair": 7,
        "prospective_only": 5,
        "target_performance_scoring": 0,
        "model_fitting": 0,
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
        "## Post-V2 Market-State Target Feasibility Designed\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Design artifact: `{DESIGN.resolve()}`; SHA-256: `{sha(DESIGN)}`.\n"
        "- Authorized target families: `12`; feasible with bounded persistence repair: `7`; prospective-only: `5`; no target ranking or performance scoring.\n"
        "- Horizons: `5, 10, 20, 40, 60`; target identity is independent of candidate identity; target timing remains `OUTCOME_ONLY`.\n"
        "- Temporal design: six chronological folds; metric and baseline contracts designed but not executed.\n"
        "- Layer-B structure persistence remains `READY`; response observation remains `NOT_READY`; Phase B `0`; holdout `false`.\n"
        "- Production/economic mutations `0`; option-outcome and counterfactual-response reads `0`; model fitting `0`; external data `0`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Market-State Target Feasibility Designed" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())
