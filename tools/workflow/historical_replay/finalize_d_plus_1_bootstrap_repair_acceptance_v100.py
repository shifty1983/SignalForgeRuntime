"""Advance only the governed workflow pointers after bounded repair acceptance."""
from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CURRENT = ROOT / "workflow/current"
PACKAGE = ROOT / "artifacts/current_run/492_repair_d_plus_1_v101_bootstrap_failure_classification_v100"
RESULT = "artifacts/current_run/492_repair_d_plus_1_v101_bootstrap_failure_classification_v100/result_v100.json"
NEXT = "PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def replace_top(path, changes):
    original = path.read_bytes()
    text = original.decode("utf-8-sig")
    spans = []
    for field, value in changes.items():
        matches = list(re.finditer(r"^  \"" + re.escape(field) + r"\":\s*", text, re.MULTILINE))
        if len(matches) != 1:
            raise ValueError(f"Expected one top-level {field}, found {len(matches)}")
        start = matches[0].end()
        _, consumed = json.JSONDecoder().raw_decode(text[start:])
        spans.append((start, start + consumed, json.dumps(value, ensure_ascii=True, separators=(",", ":"))))
    for start, end, value in sorted(spans, reverse=True):
        text = text[:start] + value + text[end:]
    json.loads(text)
    prefix = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    path.write_bytes(prefix + text.encode("utf-8"))


def main():
    result = read(PACKAGE / "result_v100.json")
    result_sha = sha(PACKAGE / "result_v100.json")
    assert result["decision"] == "D_PLUS_1_V101_BOOTSTRAP_FAILURE_CLASSIFICATION_REPAIRED"
    for name in ("workflow_contract.json", "signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = CURRENT / name
        doc = read(path)
        state = {**doc["d_plus_1_stage15_missing_execution_evidence_v100"], "bootstrap_diagnostic_result_artifact": "artifacts/current_run/491_diagnose_d_plus_1_thetadata_grpc_bootstrap_v100/result_v100.json", "bootstrap_repair_result_artifact": RESULT, "bootstrap_repair_result_sha256": result_sha, "bootstrap_failure_classification": "GRPC_CHANNEL_FAILURE", "source_access_preflight_required": True, "source_access_preflight_passed": False, "recommended_next_gate": NEXT}
        changes = {"d_plus_1_stage15_missing_execution_evidence_v100": state, "current_result": {"artifact": RESULT, "decision": result["decision"], "sha256": result_sha, "status": "CLOSED_DOCUMENTED_ACCEPTED"}, "next_gate": NEXT}
        if name == "workflow_contract.json":
            changes["last_acceptance_decision"] = result["decision"]
        else:
            changes.update(active_next_action=NEXT, active_next_stage_id="historical_d_plus_1_execution_evidence_recovery_v100", active_next_substage_id="execute_repaired_v101_source_access_preflight")
        replace_top(path, changes)
    lock_path = CURRENT / "CURRENT_WORKFLOW.lock.json"
    lock = read(lock_path)
    for name in lock["files"]:
        path = CURRENT / name
        lock["files"][name] = {"sha256": sha(path), "size_bytes": path.stat().st_size}
    lock_path.write_bytes((json.dumps(lock, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))
    print(json.dumps({"workflow_pointer_updated": True, "next_gate": NEXT, "result_sha256": result_sha}))


if __name__ == "__main__":
    main()
