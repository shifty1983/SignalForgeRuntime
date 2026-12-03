"""Advance workflow after accepted five-target market-state Phase-A feasibility."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/461_repair_post_v2_market_state_target_feasibility_classification_and_resume_full_phase_a_v100/result_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_COMPLETE_ACCEPTED"
OLD_GATE = "REPAIR_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CLASSIFICATION_AND_RESUME_FULL_PHASE_A_V100"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_RESULTS_V100"
OLD_SUBSTAGE = "repair_market_state_target_feasibility_classification"
NEXT_SUBSTAGE = "reconcile_and_freeze_market_state_target_feasibility_results"
KEY = "research_v2_market_state_target_feasibility_full_phase_a_v100"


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
    expected = {
        "decision": DECISION,
        "blocker_count": 0,
        "evaluated_target_ids": {
            "UNDERLYING_DIRECTION",
            "UNDERLYING_RETURN_MAGNITUDE",
            "UNDERLYING_REALIZED_VOLATILITY",
            "UNDERLYING_ADVERSE_EXCURSION",
            "UNDERLYING_REALIZED_VARIANCE",
        },
        "phase_a_ready_target_ids": {
            "UNDERLYING_DIRECTION",
            "UNDERLYING_RETURN_MAGNITUDE",
            "UNDERLYING_REALIZED_VOLATILITY",
            "UNDERLYING_ADVERSE_EXCURSION",
            "UNDERLYING_REALIZED_VARIANCE",
        },
    }
    if result.get("decision") != expected["decision"] or result.get("blocker_count") != expected["blocker_count"]:
        raise RuntimeError("five-target Phase-A result is not accepted")
    if set(result.get("evaluated_target_ids", [])) != expected["evaluated_target_ids"]:
        raise RuntimeError("evaluated target set mismatch")
    if set(result.get("phase_a_ready_target_ids", [])) != expected["phase_a_ready_target_ids"]:
        raise RuntimeError("Phase-A-ready target set mismatch")
    repair = result.get("classification_repair", {})
    if repair.get("historically_evaluated") != 5 or repair.get("prospective_only") != 5 or repair.get("not_feasible_with_current_authority") != 2:
        raise RuntimeError("target classification counts mismatch")
    if any(repair.get(name) for name in ("formula_changed", "identity_changed", "producer_semantics_changed", "historical_proxy_substituted")):
        raise RuntimeError("semantic mutation reported")
    matrix = result.get("matrix_counts", {})
    if matrix.get("p0") != 37 or matrix.get("p1_remaining") != 57 or matrix.get("p2") != 30 or matrix.get("p3") != 0 or matrix.get("unrelated_changes") != 0:
        raise RuntimeError("matrix counts mismatch")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(RESULT.resolve()),
        "result_sha256": sha(RESULT),
        "population": result["population"],
        "evaluated_target_ids": result["evaluated_target_ids"],
        "phase_a_ready_target_ids": result["phase_a_ready_target_ids"],
        "historically_evaluated": 5,
        "prospective_only": 5,
        "not_feasible_with_current_authority": 2,
        "positive_controls": result["positive_controls"],
        "negative_controls": result["negative_controls"],
        "determinism_mismatches": result["determinism_mismatches"],
        "matrix_counts": matrix,
        "performance_values": result["performance_values"],
        "model_fits": result["model_fits"],
        "option_outcome_reads": result["option_outcome_reads"],
        "phase_b": result["phase_b"],
        "holdout": result["holdout"],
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
        "## Post-V2 Market-State Target Feasibility Full Phase-A Complete Accepted\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Result artifact: `{RESULT.resolve()}`; SHA-256: `{sha(RESULT)}`.\n"
        "- Population: `1,232,271` rows, `193` symbols, `1,313` dates, horizons `5/10/20/40/60`.\n"
        "- Phase-A-ready targets: `UNDERLYING_DIRECTION`, `UNDERLYING_RETURN_MAGNITUDE`, `UNDERLYING_REALIZED_VOLATILITY`, `UNDERLYING_ADVERSE_EXCURSION`, and `UNDERLYING_REALIZED_VARIANCE`.\n"
        "- Reclassified unavailable targets remain `UNDERLYING_REALIZED_RANGE` and `UNDERLYING_PATH_ASYMMETRY`; prospective-only targets remain `5`; formulas, identities, and producer semantics were unchanged.\n"
        "- Positive controls `5/5`; negative controls `14/14 rejected`; determinism mismatches `0`; scoring/model fits/option-outcome reads/Phase B/holdout `0/0/0/0/false`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Market-State Target Feasibility Full Phase-A Complete Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
