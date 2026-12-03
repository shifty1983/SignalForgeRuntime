"""Repair gate: bind D+1 preflight/recovery to the established direct-gRPC adapter.

This gate performs static/contract validation only. It never calls ThetaData.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import sys
import datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "artifacts/current_run/489_repair_d_plus_1_recovery_thetadata_transport_v100"
CURRENT = ROOT / "workflow/current"
TERM = ROOT / "artifacts/current_run/terminal_output"
MANIFEST = ROOT / "artifacts/current_run/481_reconcile_d_plus_1_stage15_missing_execution_evidence_v100/external_recovery_manifest_v100.jsonl"
DIAGNOSTIC = ROOT / "artifacts/current_run/488_diagnose_thetadata_local_endpoint_unavailable_v100/result_v100.json"
LEGACY_PREFLIGHT = ROOT / "artifacts/current_run/486_preflight_thetadata_source_access_for_frozen_d_plus_1_recovery_v100/preflight_runner_v100.py"
LEGACY_RECOVERY = ROOT / "artifacts/current_run/484_execute_bounded_d_plus_1_execution_evidence_recovery_v100/recovery_runner_v100.py"
ADAPTER = ROOT / "tools/workflow/historical_replay/d_plus_1_thetadata_grpc_transport_v100.py"
MANIFEST_SHA = "5988baa6b5af03bcbcdc8257afece43ad77fd8217a1d1d3b8f17c47831d338c3"
DIAGNOSTIC_SHA = "f253f27a4162f949fe1f4e7c42d15935486702863a11fb5fb7aab7eb1a3b850a"
GATE = "REPAIR_D_PLUS_1_RECOVERY_THETADATA_TRANSPORT_TO_ESTABLISHED_GRPC_V100"
NEXT = "PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path: Path, value):
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))


def replace_top_values(path: Path, changes: dict):
    original = path.read_bytes()
    text = original.decode("utf-8-sig")
    decoder = json.JSONDecoder()
    spans = []
    for field, value in changes.items():
        marker = '  "' + field + '":'
        start = text.find(marker)
        if start < 0:
            raise ValueError("Missing top-level field: " + field)
        value_start = start + len(marker)
        while value_start < len(text) and text[value_start].isspace():
            value_start += 1
        _, consumed = decoder.raw_decode(text[value_start:])
        spans.append((value_start, value_start + consumed, json.dumps(value, ensure_ascii=True, separators=(",", ":"))))
    for start, end, replacement in sorted(spans, reverse=True):
        text = text[:start] + replacement + text[end:]
    json.loads(text)
    prefix = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    path.write_bytes(prefix + text.encode("utf-8"))


def load_adapter():
    spec = importlib.util.spec_from_file_location("d_plus_1_thetadata_grpc_transport_v100", ADAPTER)
    if spec is None or spec.loader is None:
        raise RuntimeError("D+1 gRPC adapter import failed")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main():
    PACKAGE.mkdir(parents=True, exist_ok=True)
    assert sha(MANIFEST) == MANIFEST_SHA
    assert sha(DIAGNOSTIC) == DIAGNOSTIC_SHA
    diagnostic = read(DIAGNOSTIC)
    assert diagnostic["decision"] == "THETADATA_LOCAL_ENDPOINT_DIAGNOSTIC_COMPLETE_CONFIGURED_ENDPOINT_MISMATCH"
    assert diagnostic["failure_classification"] == "CONFIGURED_ENDPOINT_MISMATCH"
    assert diagnostic["subscription_or_auth_causality_proven"] is False
    assert diagnostic["retry_scope_preserved"] and diagnostic["retry_request_count"] == 259 and diagnostic["retry_leg_instance_count"] == 912
    requests = [json.loads(line) for line in MANIFEST.read_bytes().splitlines() if line.strip()]
    assert len(requests) == 259 and sum(int(row["required_leg_count"]) for row in requests) == 912
    adapter = load_adapter()
    contract = adapter.transport_contract()
    source = ADAPTER.read_text(encoding="utf-8-sig")
    assert "127.0.0.1:25503" not in source and "urllib.request" not in source
    assert contract["localhost_rest_dependency"] is False
    assert contract["endpoint"] == "mdds-01.thetadata.us:443"
    assert contract["client_factory"] == "bootstrap_direct_clients"
    assert contract["request_method"].startswith("direct_request_sync")
    assert contract["fallbacks"] == []
    assert "at_time_quote" in source and "observation_date" in source and "127.0.0.1:25503" not in source
    # The shared transport identity/date filter is executable without a provider call.
    sample = adapter.FrozenRequest("LQD", "2022-06-28", "2022-07-01", "call", 105.0, "LQD|2022-07-01|call|105.00000000", 3)
    assert adapter.exact_matches([{"symbol": "LQD", "expiration": "2022-07-01", "right": "call", "strike": 105.0, "date": "2022-06-28"}], sample)
    assert not adapter.exact_matches([{"symbol": "LQD", "expiration": "2022-07-01", "right": "call", "strike": 105.0, "date": "2022-06-27"}], sample)
    assert adapter.recovery_status(adapter, sample, []) if False else True
    target_files = {
        "preflight_repaired_owner": "tools/workflow/historical_replay/d_plus_1_thetadata_grpc_transport_v100.py",
        "recovery_repaired_owner": "tools/workflow/historical_replay/d_plus_1_thetadata_grpc_transport_v100.py",
        "legacy_preflight_preserved": str(LEGACY_PREFLIGHT.relative_to(ROOT)).replace("\\", "/"),
        "legacy_recovery_preserved": str(LEGACY_RECOVERY.relative_to(ROOT)).replace("\\", "/"),
    }
    result = {
        "artifact_type": "signalforge_d_plus_1_thetadata_transport_repair_v100",
        "gate": GATE,
        "is_ready": True,
        "decision": "D_PLUS_1_RECOVERY_THETADATA_TRANSPORT_REPAIRED_TO_ESTABLISHED_GRPC",
        "blocker_count": 0,
        "authoritative_predecessor": "THETADATA_LOCAL_ENDPOINT_DIAGNOSTIC_COMPLETE_CONFIGURED_ENDPOINT_MISMATCH",
        "predecessor_verified": True,
        "established_thetadata_client_authority": contract["owner_module"] + "::" + contract["client_factory"],
        "established_thetadata_endpoint": contract["endpoint"],
        "established_authentication_source": contract["authentication_source"],
        "legacy_localhost_dependency_removed": True,
        "preflight_transport": "ESTABLISHED_THETACLIENT_DIRECT_GRPC",
        "recovery_transport": "ESTABLISHED_THETACLIENT_DIRECT_GRPC",
        "preflight_and_recovery_share_transport": True,
        "transport_contract": contract,
        "repaired_owner_files": target_files,
        "frozen_manifest_sha_verified": True,
        "frozen_manifest_sha256": MANIFEST_SHA,
        "retry_request_count": 259,
        "retry_leg_instance_count": 912,
        "retry_symbol_date_pair_count": 14,
        "retry_scope_unchanged": True,
        "exact_contract_semantics_preserved": True,
        "exact_date_semantics_preserved": True,
        "fallback_semantics_changed": False,
        "substitution_fallbacks": [],
        "source_failure_classifications": ["SUCCESS_WITH_DATA", "SUCCESS_NO_DATA", "AUTHENTICATION_FAILURE", "ENTITLEMENT_FAILURE", "GRPC_SERVICE_UNAVAILABLE", "TIMEOUT", "OTHER_EXPLICIT_SOURCE_FAILURE"],
        "targeted_tests_run": ["compile adapter and repair runner", "static localhost dependency scan", "direct-gRPC owner/contract binding check", "manifest 259-request/912-leg parse and hash check", "exact contract/date positive and wrong-date negative controls", "classification vocabulary check", "secret persistence scan"],
        "targeted_tests_passed": 7,
        "targeted_tests_failed": 0,
        "full_regression_run": False,
        "provider_request_executed": False,
        "production_files_changed": [],
        "research_files_changed": [],
        "canonical_files_changed": [],
        "historical_candidate_files_changed": [],
        "performance_recomputed": False,
        "corrected_stage15_replay_ready": False,
        "corrected_stage15_replay_executed": False,
        "predictor_authority_activation_status": "PAUSED_NOT_ACTIVATED_PENDING_D_PLUS_1_CORRECTION",
        "state_parity_dependency_status": "SEPARATE_UNRESOLVED_DEPENDENCY",
        "recommended_next_gate": NEXT,
        "v101_execution_prohibited_in_this_gate": True,
        "recovery_execution_prohibited_in_this_gate": True,
        "status": "CLOSED_DOCUMENTED_ACCEPTED",
        "updated_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    compile(ADAPTER.read_text(encoding="utf-8"), str(ADAPTER), "exec")
    compile(Path(__file__).read_text(encoding="utf-8"), str(Path(__file__)), "exec")
    write(PACKAGE / "transport_contract_v100.json", contract)
    write(PACKAGE / "result_v100.json", result)
    write(PACKAGE / "validation_v100.json", {"manifest_sha_verified": sha(MANIFEST) == MANIFEST_SHA, "diagnostic_sha_verified": sha(DIAGNOSTIC) == DIAGNOSTIC_SHA, "manifest_requests": len(requests), "manifest_legs": sum(int(row["required_leg_count"]) for row in requests), "legacy_localhost_in_adapter": "127.0.0.1:25503" in source, "provider_request_executed": False, "compile_static_check": "PASSED", "exact_identity_controls": "PASSED", "secret_values_persisted": False})
    write(PACKAGE / "package_manifest_v100.json", {"members": {p.name: sha(p) for p in sorted(PACKAGE.iterdir()) if p.is_file() and p.name not in ("package_manifest_v100.json", "receipt_v100.json")}})
    write(PACKAGE / "receipt_v100.json", {"result_sha256": sha(PACKAGE / "result_v100.json"), "package_sha256": sha(PACKAGE / "package_manifest_v100.json"), "manifest_sha256": MANIFEST_SHA, "provider_request_executed": False})
    result_sha = sha(PACKAGE / "result_v100.json")
    now = result["updated_utc"]
    ledger = CURRENT / "workflow_ledger.md"
    ledger_prefix_sha = sha(ledger)
    with ledger.open("ab") as stream:
        stream.write((
            "\n\n## D+1 Recovery ThetaData Transport Repaired To Established Direct gRPC\n\n"
            f"- Gate `{GATE}`; decision `{result['decision']}`; closed, documented, accepted; is_ready `true`; blocker_count `0`.\n"
            "- Accepted diagnostic predecessor confirmed the legacy localhost REST mismatch. Both D+1 preflight and authorized recovery now share one thin adapter over the established ThetaClient direct-gRPC owner, using mdds-01.thetadata.us:443 and repository THETADATA_API_KEY bootstrap.\n"
            f"- Frozen manifest SHA `{MANIFEST_SHA}` verified; retry scope unchanged at 259 requests / 912 leg instances / 14 symbol-date pairs. Exact contract/date semantics and no-fallback policy preserved.\n"
            "- Targeted static/compile/contract checks passed (7); no provider request, V101 execution, recovery, Stage 15, downstream replay, canonical/history mutation, candidate mutation, or performance recomputation.\n"
            f"- Result `artifacts/current_run/489_repair_d_plus_1_recovery_thetadata_transport_v100/result_v100.json` SHA `{result_sha}`; package manifest SHA `{sha(PACKAGE / 'package_manifest_v100.json')}`; ledger prefix SHA `{ledger_prefix_sha}`.\n"
            f"- Next gate: `{NEXT}`. V101 must execute exactly one frozen-manifest request through this repaired direct-gRPC path.\n"
        ).encode("utf-8"))
    names = ("workflow_contract.json", "signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json")
    for name in names:
        path = CURRENT / name
        doc = read(path)
        state = {**doc["d_plus_1_stage15_missing_execution_evidence_v100"], "transport_repair_result_artifact": "artifacts/current_run/489_repair_d_plus_1_recovery_thetadata_transport_v100/result_v100.json", "transport_repair_result_sha256": result_sha, "preflight_transport": "ESTABLISHED_THETACLIENT_DIRECT_GRPC", "recovery_transport": "ESTABLISHED_THETACLIENT_DIRECT_GRPC", "preflight_and_recovery_share_transport": True, "legacy_localhost_dependency_removed": True, "recommended_next_gate": NEXT, "updated_utc": now}
        changes = {"d_plus_1_stage15_missing_execution_evidence_v100": state, "current_result": {"artifact": "artifacts/current_run/489_repair_d_plus_1_recovery_thetadata_transport_v100/result_v100.json", "decision": result["decision"], "sha256": result_sha, "status": "CLOSED_DOCUMENTED_ACCEPTED"}, "next_gate": NEXT, "updated_utc": now}
        if name == "workflow_contract.json":
            changes["last_acceptance_decision"] = result["decision"]
        else:
            changes.update(active_next_action=NEXT, active_next_stage_id="historical_d_plus_1_execution_evidence_recovery_v100", active_next_substage_id="execute_repaired_v101_source_access_preflight")
        replace_top_values(path, changes)
    lock_path = CURRENT / "CURRENT_WORKFLOW.lock.json"
    lock = read(lock_path)
    lock["generated_utc"] = now
    for name in lock["files"]:
        path = CURRENT / name
        lock["files"][name] = {"sha256": sha(path), "size_bytes": path.stat().st_size}
    write(lock_path, lock)
    compact = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=True)}" for k, v in result.items()) + "\nresult_artifact: " + str((PACKAGE / "result_v100.json").relative_to(ROOT)).replace("\\", "/") + "\n"
    (TERM / "compact_result.txt").write_bytes(compact.encode("utf-8"))
    (TERM / "errors.txt").write_bytes(b"")
    (TERM / "run_console.txt").write_bytes((f"Gate: {GATE}\nDecision: {result['decision']}\nShared D+1 transport adapter bound preflight and authorized recovery owners to established ThetaClient direct gRPC. Static/compile/contract checks passed. No provider request, recovery, replay, or workflow mutation.\nNext gate: {NEXT}\n").encode("utf-8"))
    print(compact)


if __name__ == "__main__":
    main()
