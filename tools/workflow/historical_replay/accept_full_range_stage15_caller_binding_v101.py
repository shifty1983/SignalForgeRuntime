import hashlib, json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RESULT = ROOT / "artifacts/current_run/501_bind_full_range_stage15_caller_v101/result_v100.json"
CURRENT = ROOT / "workflow/current"
NEXT = "EXECUTE_CORRECTED_D_PLUS_1_STAGE15_REPLAY_V101"
NOW = datetime.now(timezone.utc).isoformat()

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

result = json.loads(RESULT.read_text(encoding="utf-8"))
assert result["is_ready"] and result["decision"] == "FULL_RANGE_STAGE15_CALLER_BOUND_TO_ACCEPTED_EXECUTION_DATE_MAPPING_V101"
artifact = "artifacts/current_run/501_bind_full_range_stage15_caller_v101/result_v100.json"
record = {"artifact": artifact, "decision": result["decision"], "sha256": digest(RESULT), "status": "CLOSED_DOCUMENTED_ACCEPTED"}
for name in ("signalforge_current_workflow.json", "workflow_contract.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
    path = CURRENT / name
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    payload["next_gate"] = NEXT
    payload["current_result"] = record
    payload["updated_utc"] = NOW
    if name == "signalforge_current_workflow.json":
        payload["active_next_action"] = NEXT
    path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")

lock = CURRENT / "CURRENT_WORKFLOW.lock.json"
lock_payload = json.loads(lock.read_text(encoding="utf-8-sig"))
for name in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
    p = CURRENT / name
    lock_payload["files"][name] = {"sha256": digest(p), "size_bytes": p.stat().st_size}
lock_payload["generated_utc"] = NOW
lock.write_text(json.dumps(lock_payload, indent=2) + "\n", encoding="utf-8")

ledger = CURRENT / "workflow_ledger.md"
with ledger.open("a", encoding="utf-8") as f:
    f.write("\n## Full-Range Stage 15 Caller Bound To Accepted D+1 Mapping\n\n")
    f.write("- Accepted the bounded caller repair binding `decision_date -> intended_entry_date` from the frozen mapping artifact (SHA `0ac70c510f630bb52f5584e8381b8d139b3e3d3f43c52e2da958d5fac28ad7d7`) into the full-range Stage 15 call.\n")
    f.write("- Caller canary passed for ordinary, weekend, and holiday mapping transitions; one ordinary event executed through the actual full-range caller, and two frozen non-execution cases remained non-executable.\n")
    f.write("- No full Stage 15 replay, downstream stages, canonical/history mutation, candidate mutation, or performance recomputation occurred.\n")
    f.write(f"- Result `{artifact}`; next gate: `{NEXT}`.\n")

compact = {"is_ready": True, "decision": "FULL_RANGE_STAGE15_CALLER_BINDING_V101_ACCEPTED", "blocker_count": 0, "next_gate": NEXT, "result_artifact": artifact, "result_sha256": record["sha256"], "full_stage15_replay_executed": False, "stage16_executed": False, "stage17_executed": False, "stage18_rebuilt": False, "stage21_rebuilt": False, "performance_recomputed": False}
term = ROOT / "artifacts/current_run/terminal_output"
term.joinpath("compact_result.txt").write_text("\n".join(f"{k}: {str(v).lower() if isinstance(v,bool) else v}" for k,v in compact.items()) + "\n", encoding="utf-8")
term.joinpath("errors.txt").write_text("", encoding="utf-8")
term.joinpath("run_console.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
print(json.dumps(compact, sort_keys=True))
