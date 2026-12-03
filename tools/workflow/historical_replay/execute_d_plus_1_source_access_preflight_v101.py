"""One-request V101 D+1 source-access preflight through repaired direct gRPC."""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "artifacts/current_run/490_preflight_thetadata_source_access_for_frozen_d_plus_1_recovery_v101"
TERM = ROOT / "artifacts/current_run/terminal_output"
CURRENT = ROOT / "workflow/current"
MANIFEST = ROOT / "artifacts/current_run/481_reconcile_d_plus_1_stage15_missing_execution_evidence_v100/external_recovery_manifest_v100.jsonl"
PREDECESSOR = ROOT / "artifacts/current_run/489_repair_d_plus_1_recovery_thetadata_transport_v100/result_v100.json"
ADAPTER = ROOT / "tools/workflow/historical_replay/d_plus_1_thetadata_grpc_transport_v100.py"
MANIFEST_SHA = "5988baa6b5af03bcbcdc8257afece43ad77fd8217a1d1d3b8f17c47831d338c3"
PREDECESSOR_SHA = "94e84aa68097451876dbc3a5f3772a1df17de55beceda5f85f5d6494a38543c0"
GATE = "PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101"
SUCCESS_NEXT = "EXECUTE_BOUNDED_D_PLUS_1_EXECUTION_EVIDENCE_RECOVERY_V101"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))


def load_adapter():
    spec = importlib.util.spec_from_file_location("d_plus_1_grpc_adapter_v100", ADAPTER)
    if spec is None or spec.loader is None:
        raise RuntimeError("repaired direct-gRPC adapter unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def classify_bootstrap(owner, exc):
    text = f"{type(exc).__name__} {exc}".lower()
    if "entitlement" in text or "subscription" in text:
        return "ENTITLEMENT_FAILURE"
    if "auth" in text or "credential" in text or "unauthorized" in text or "permission" in text:
        return "AUTHENTICATION_FAILURE"
    if "timeout" in text or "deadline" in text:
        return "TIMEOUT"
    # This branch is reached only while bootstrap_direct_clients is constructing
    # the client.  No provider option request has executed yet, so a channel
    # construction refusal must not be reported as provider service failure.
    if "connect" in text or "unavailable" in text or "refused" in text or "reset" in text:
        return "TCP_CONNECTION_FAILURE"
    return "OTHER_EXPLICIT_SOURCE_FAILURE"


def top_replace(path, changes):
    original = path.read_bytes()
    text = original.decode("utf-8-sig")
    spans = []
    for field, value in changes.items():
        matches = list(re.finditer(r"^  \"" + re.escape(field) + r"\":\s*", text, re.MULTILINE))
        if len(matches) != 1:
            raise ValueError(f"top-level field {field} count {len(matches)}")
        start = matches[0].end()
        _, consumed = json.JSONDecoder().raw_decode(text[start:])
        spans.append((start, start + consumed, json.dumps(value, ensure_ascii=True, separators=(",", ":"))))
    for start, end, value in sorted(spans, reverse=True):
        text = text[:start] + value + text[end:]
    json.loads(text)
    prefix = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    path.write_bytes(prefix + text.encode("utf-8"))


def main():
    PACKAGE.mkdir(parents=True, exist_ok=True)
    assert sha(MANIFEST) == MANIFEST_SHA
    assert sha(PREDECESSOR) == PREDECESSOR_SHA
    predecessor = read(PREDECESSOR)
    assert predecessor["decision"] == "D_PLUS_1_RECOVERY_THETADATA_TRANSPORT_REPAIRED_TO_ESTABLISHED_GRPC"
    requests = [json.loads(line) for line in MANIFEST.read_bytes().splitlines() if line.strip()]
    assert len(requests) == 259 and sum(int(row["required_leg_count"]) for row in requests) == 912
    request = requests[0]
    adapter = load_adapter()
    owner = None
    client = None
    rows = None
    exception = None
    bootstrap_started = dt.datetime.now(dt.timezone.utc).isoformat()
    try:
        owner, client = adapter.bootstrap(ROOT)
        try:
            rows = adapter.request_symbol_date(owner, client, adapter.FrozenRequest(request["symbol"], request["observation_date"], request["expiration"], request["right"], float(request["strike"]), request["contract_identity"], int(request["required_leg_count"])))
        except Exception as exc:
            exception = exc
    except Exception as exc:
        exception = exc
    frozen = adapter.FrozenRequest(request["symbol"], request["observation_date"], request["expiration"], request["right"], float(request["strike"]), request["contract_identity"], int(request["required_leg_count"]))
    if exception is not None:
        classification = adapter.classify_exception(owner, exception) if owner is not None else classify_bootstrap(owner, exception)
        exact_count = 0
        returned_count = 0
        response_digest = None
        response_data = False
    else:
        classification = adapter.classify_response(owner, frozen, rows)["transport_status"]
        exact_count = len(adapter.exact_matches(rows or [], frozen))
        returned_count = len(rows or [])
        response_digest = hashlib.sha256(json.dumps(rows or [], sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str).encode("utf-8")).hexdigest()
        response_data = bool(rows)
    source_proven = classification in {"SUCCESS_WITH_DATA", "SUCCESS_NO_DATA"}
    result = {
        "artifact_type": "signalforge_d_plus_1_source_access_preflight_v101",
        "gate": GATE,
        "is_ready": source_proven,
        "decision": "THETADATA_SOURCE_ACCESS_PREFLIGHT_V101_PASSED" if source_proven else "THETADATA_SOURCE_ACCESS_PREFLIGHT_V101_FAILED_RETRY_STATE_PRESERVED",
        "blocker_count": 0 if source_proven else 1,
        "predecessor_verified": True,
        "predecessor_decision": predecessor["decision"],
        "predecessor_sha256": PREDECESSOR_SHA,
        "transport": "ESTABLISHED_THETACLIENT_DIRECT_GRPC",
        "endpoint": adapter.AUTHORITY_ENDPOINT,
        "authentication_method": adapter.AUTHENTICATION_SOURCE,
        "frozen_manifest_sha_verified": True,
        "frozen_manifest_changed": False,
        "frozen_manifest_sha256": MANIFEST_SHA,
        "preflight_request_count": 1,
        "preflight_request_key": {k: request[k] for k in ("symbol", "observation_date", "expiration", "right", "strike", "contract_identity")},
        "provider_request_executed": owner is not None,
        "provider_reached": owner is not None and exception is None,
        "authenticated_response_received": source_proven,
        "terminal_classification": classification,
        "bootstrap_started_utc": bootstrap_started,
        "completed_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "exact_contract_requested": True,
        "exact_date_requested": True,
        "fallback_used": False,
        "substitution_used": False,
        "response_data_present": response_data,
        "response_record_count": returned_count,
        "exact_contract_match_count": exact_count,
        "response_provenance_recorded": True,
        "response_digest_sha256": response_digest,
        "source_access_proven": source_proven,
        "recovery_execution_authorized": source_proven,
        "retry_request_count": 259,
        "retry_leg_instance_count": 912,
        "retry_scope_unchanged": True,
        "production_files_changed": [],
        "research_files_changed": [],
        "canonical_files_changed": [],
        "historical_candidate_files_changed": [],
        "performance_recomputed": False,
        "corrected_stage15_replay_ready": False,
        "corrected_stage15_replay_executed": False,
        "predictor_authority_activation_status": "PAUSED_NOT_ACTIVATED_PENDING_D_PLUS_1_CORRECTION",
        "state_parity_dependency_status": "SEPARATE_UNRESOLVED_DEPENDENCY",
        "full_regression_run": False,
        "raw_quote_persisted": False,
        "recovery_requests_executed": 0,
        "historical_evidence_reclassified": 0,
        "recommended_next_gate": SUCCESS_NEXT if source_proven else GATE,
        "exception_type": type(exception).__name__ if exception else None,
        "exception_text_persisted": bool(exception),
        "status": "CLOSED_DOCUMENTED_ACCEPTED" if source_proven else "BLOCKED_DOCUMENTED_RETRY_STATE_PRESERVED",
    }
    write(PACKAGE / "result_v100.json", result)
    write(PACKAGE / "preflight_evidence_v100.json", {"request_key": result["preflight_request_key"], "transport": result["transport"], "endpoint": result["endpoint"], "terminal_classification": classification, "response_record_count": returned_count, "exact_contract_match_count": exact_count, "response_digest_sha256": response_digest, "raw_quote_persisted": False, "credentials_persisted": False})
    write(PACKAGE / "validation_v100.json", {"manifest_sha_verified": sha(MANIFEST) == MANIFEST_SHA, "predecessor_sha_verified": sha(PREDECESSOR) == PREDECESSOR_SHA, "manifest_request_count": len(requests), "manifest_leg_count": sum(int(row["required_leg_count"]) for row in requests), "preflight_request_count": 1, "recovery_requests_executed": 0, "fallback_used": False, "substitution_used": False, "raw_quote_persisted": False, "exact_date_semantics": True})
    write(PACKAGE / "package_manifest_v100.json", {"members": {p.name: sha(p) for p in sorted(PACKAGE.iterdir()) if p.is_file() and p.name not in ("package_manifest_v100.json", "receipt_v100.json")}})
    write(PACKAGE / "receipt_v100.json", {"result_sha256": sha(PACKAGE / "result_v100.json"), "package_sha256": sha(PACKAGE / "package_manifest_v100.json"), "manifest_sha256": MANIFEST_SHA, "preflight_request_count": 1, "recovery_requests_executed": 0})
    if source_proven:
        now = result["completed_utc"]
        for name in ("workflow_contract.json", "signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json"):
            path = CURRENT / name
            doc = read(path)
            state = {**doc["d_plus_1_stage15_missing_execution_evidence_v100"], "v101_preflight_result_artifact": "artifacts/current_run/490_preflight_thetadata_source_access_for_frozen_d_plus_1_recovery_v101/result_v100.json", "v101_preflight_result_sha256": sha(PACKAGE / "result_v100.json"), "v101_terminal_classification": classification, "source_access_proven": True, "recovery_execution_authorized": True, "recommended_next_gate": SUCCESS_NEXT, "updated_utc": now}
            changes = {"d_plus_1_stage15_missing_execution_evidence_v100": state, "current_result": {"artifact": "artifacts/current_run/490_preflight_thetadata_source_access_for_frozen_d_plus_1_recovery_v101/result_v100.json", "decision": result["decision"], "sha256": sha(PACKAGE / "result_v100.json"), "status": "CLOSED_DOCUMENTED_ACCEPTED"}, "next_gate": SUCCESS_NEXT, "updated_utc": now}
            if name == "workflow_contract.json": changes["last_acceptance_decision"] = result["decision"]
            else: changes.update(active_next_action=SUCCESS_NEXT, active_next_stage_id="historical_d_plus_1_execution_evidence_recovery_v101", active_next_substage_id="execute_same_frozen_manifest_recovery_v101")
            top_replace(path, changes)
        lock_path = CURRENT / "CURRENT_WORKFLOW.lock.json"
        lock = read(lock_path)
        for name in lock["files"]:
            path = CURRENT / name
            lock["files"][name] = {"sha256": sha(path), "size_bytes": path.stat().st_size}
        write(lock_path, lock)
    compact = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=True)}" for k, v in result.items()) + "\nresult_artifact: " + str((PACKAGE / "result_v100.json").relative_to(ROOT)).replace("\\", "/") + "\n"
    (TERM / "compact_result.txt").write_bytes(compact.encode("utf-8"))
    (TERM / "errors.txt").write_bytes(b"" if source_proven else (f"{classification}: repaired direct-gRPC V101 preflight did not prove source access; frozen retry scope preserved.\n").encode("utf-8"))
    (TERM / "run_console.txt").write_bytes((f"Gate: {GATE}\nDecision: {result['decision']}\nExactly one frozen-manifest request executed through established ThetaClient direct gRPC; no recovery, replay, or quote persistence.\nClassification: {classification}\nNext gate: {result['recommended_next_gate']}\n").encode("utf-8"))
    print(compact)


if __name__ == "__main__":
    main()
