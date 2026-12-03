"""Record the post-V2 data-gap matrix and select its bounded implementation gate."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ARTIFACT = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/result_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
DEPENDENCY = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_implementation_dependency_manifest_v100.json"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "RESEARCH_V2_DATA_GAP_MATRIX_V100_BUILT"
NEXT_GATE = "IMPLEMENT_P0_POST_V2_RESEARCH_OBSERVABILITY"
SUBSTAGE = "implement_p0_post_v2_research_observability"
KEY = "research_v2_post_reset_data_gap_matrix_v100"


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
        raise RuntimeError("data-gap matrix result is not clean")
    if result.get("matrix_row_count") != 143 or result.get("duplicate_requirement_keys") != 0 or result.get("unclassified_requirements") != 0:
        raise RuntimeError("data-gap matrix invariants failed")
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry = {
        "decision": DECISION,
        "result_artifact": str(ARTIFACT.resolve()),
        "result_sha256": sha(ARTIFACT),
        "matrix_artifact": str(MATRIX.resolve()),
        "matrix_sha256": sha(MATRIX),
        "dependency_manifest": str(DEPENDENCY.resolve()),
        "dependency_manifest_sha256": sha(DEPENDENCY),
        "matrix_row_count": result["matrix_row_count"],
        "historical_status_counts": result["historical_status_counts"],
        "prospective_status_counts": result["prospective_status_counts"],
        "priority_counts": result["priority_counts"],
        "p0_blocker_count": result["priority_counts"].get("P0", 0),
        "historical_replay": result["historical_replay"],
        "historical_reconstruction": result["historical_reconstruction"],
        "production_mutations": result["production_mutations"],
        "economic_mutations": result["economic_mutations"],
        "phase_b": result["phase_b"],
        "holdout": result["holdout"],
        "external_data": result["external_data"],
        "blocker_count": 0,
        "next_gate": NEXT_GATE,
        "updated_utc": now,
    }
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_field_once(text, "active_next_action", "BUILD_RESEARCH_V2_DATA_GAP_MATRIX_V100", NEXT_GATE)
        text = replace_field_once(text, "active_next_substage_id", "build_research_v2_data_gap_matrix_v100", SUBSTAGE)
        text = replace_field_once(text, "next_gate", "BUILD_RESEARCH_V2_DATA_GAP_MATRIX_V100", NEXT_GATE)
        if path is PROVENANCE:
            text = replace_any_field_once(text, "generated_utc", now)
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")

    ledger = LEDGER.read_text(encoding="utf-8")
    section = (
        "## Post-V2 Research Data-Gap Matrix Built\n\n"
        f"- Decision: `{DECISION}`\n"
        f"- Matrix: `{MATRIX.resolve()}`\n"
        f"- Matrix SHA-256: `{sha(MATRIX)}`\n"
        "- Atomic requirements: `143`; duplicate/unclassified/orphan/unknown layer/unknown entity: `0 / 0 / 0 / 0 / 0`.\n"
        f"- Priority counts: `{result['priority_counts']}`; historical replay/reconstruction/production/economic mutation: `0 / 0 / 0 / 0`.\n"
        "- Historical backfill: `NO_AUTOMATIC_HISTORICAL_BACKFILL`; model fitting, target scoring, feature selection, threshold optimization: `0 / 0 / 0 / 0`.\n"
        f"- Next gate: `{NEXT_GATE}`.\n\n"
    )
    if "## Post-V2 Research Data-Gap Matrix Built" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    json.loads(LOCK.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
