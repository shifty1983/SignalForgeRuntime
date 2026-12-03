"""Correct top-level workflow pointers for the already-recorded repair acceptance."""
from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CURRENT = ROOT / "workflow/current"
PACKAGE = ROOT / "artifacts/current_run/489_repair_d_plus_1_recovery_thetadata_transport_v100"
NEXT = "PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101"
RESULT = "artifacts/current_run/489_repair_d_plus_1_recovery_thetadata_transport_v100/result_v100.json"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def write(path, value):
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))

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
    for start, end, replacement in sorted(spans, reverse=True):
        text = text[:start] + replacement + text[end:]
    json.loads(text)
    prefix = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    path.write_bytes(prefix + text.encode("utf-8"))

def main():
    result = read(PACKAGE / "result_v100.json")
    result_sha = sha(PACKAGE / "result_v100.json")
    assert result["decision"] == "D_PLUS_1_RECOVERY_THETADATA_TRANSPORT_REPAIRED_TO_ESTABLISHED_GRPC"
    assert result["recommended_next_gate"] == NEXT
    for name in ("workflow_contract.json", "signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
        path = CURRENT / name
        doc = read(path)
        state = {**doc["d_plus_1_stage15_missing_execution_evidence_v100"], "transport_repair_result_artifact": RESULT, "transport_repair_result_sha256": result_sha, "preflight_transport": "ESTABLISHED_THETACLIENT_DIRECT_GRPC", "recovery_transport": "ESTABLISHED_THETACLIENT_DIRECT_GRPC", "preflight_and_recovery_share_transport": True, "legacy_localhost_dependency_removed": True, "recommended_next_gate": NEXT}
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
    write(lock_path, lock)
    print(json.dumps({"top_level_workflow_pointer_corrected": True, "next_gate": NEXT, "result_sha256": result_sha, "workflow_lock_updated": True}))

if __name__ == "__main__":
    main()
