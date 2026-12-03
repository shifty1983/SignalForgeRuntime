from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
sys.path.insert(0, str(ROOT))

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as registry


def _roots():
    rid = uuid.uuid4().hex
    repo_fixture = ROOT / ".isolated" / ("admin-v102-" + rid)
    repo_fixture.mkdir(parents=True)
    temp = Path(tempfile.gettempdir()) / ".isolated" / ("admin-v102-" + rid)
    temp.mkdir(parents=True)
    source = ROOT / "workflow/governance/decision_registry_v100"
    target = temp / "registry"
    target.mkdir()
    for item in source.glob("*.json"):
        shutil.copyfile(item, target / item.name)
    return repo_fixture, target


def _evidence(repo_fixture: Path, tag: str) -> tuple[dict, dict]:
    path = repo_fixture / f"{tag}.json"
    body = {"fixture_only": True, "tag": tag}
    path.write_bytes(registry.canonical(body) + b"\n")
    key = tag.replace("-", "_")
    return {key: hashlib.sha256(path.read_bytes()).hexdigest()}, {key: path.relative_to(ROOT).as_posix()}


def _decision(repo_fixture: Path, root: Path, operation: str) -> Path:
    state = registry.verify_registry(root, repo=ROOT)
    gate, dtype, decision, target, _defer = registry.OPS[operation]
    hashes, paths = _evidence(repo_fixture, f"proof-{operation}-{uuid.uuid4().hex[:6]}")
    scope = {"scope_class": "ADMINISTRATIVE_ONLY", "production_authority_granted": False,
             "operation": operation, "gate_id": gate, "next_admin_gate": target,
             "charter_sha256": registry.CHARTER, "registry_sequence": state["event_count"],
             "registry_head_sha256": state["head_sha256"],
             "source_sha256": {paths[k]: v for k, v in hashes.items()},
             "evidence": [{"path": paths[k], "sha256": v} for k, v in hashes.items()],
             "fixture_only": True}
    evidence_hash = next(iter(hashes.values()))
    if operation == "defer-journal":
        scope.update(policy_status="UNACCEPTED_INACTIVE", phase_journal_activation=False,
                     current_gate=gate, successor_gate=target,
                     reason="Prioritize the bounded June 27 recovery gate.",
                     reconsideration_condition="Reconsider after the June 27 decision is resolved.")
    elif operation == "accept-exception-policy":
        scope.update(amendment_sha256=evidence_hash, prefix_erratum_sha256=evidence_hash,
                     policy_amendment_id="sustain103-june27-exception-policy-v100",
                     phase_journal_activation=False)
    elif operation == "qualify-exception-source":
        scope.update(candidate_zip_sha256=evidence_hash, source_inventory_sha256=evidence_hash,
                     effective_source_map_sha256=evidence_hash, forecast_binding_sha256=evidence_hash,
                     accepted_prefix_proof_sha256=evidence_hash)
    elif operation == "authorize-june27-exception":
        scope.update(historical_date="2023-06-27",
                     failed_attempt_id="b6d0a70da88a4888903ee5d6734b9158",
                     exception_attempt_id=uuid.uuid4().hex,
                     failed_phase="UNKNOWN_PHASE", ordinary_attempt_count=1,
                     max_attempts=1, retry_dates=[],
                     parent_plan_sha256=registry.PARENT_PLAN_SHA256,
                     source_binding_count=73, source_bindings_sha256=registry.SOURCE_BINDINGS_SHA256,
                     effective_source_map_sha256=registry.EFFECTIVE_SOURCE_MAP_SHA256,
                     accepted_prefix_proof_sha256=registry.ACCEPTED_PREFIX_SHA256,
                     failed_attempt_evidence_sha256=evidence_hash,
                     original_stop_sha256=evidence_hash,
                     original_lease_evidence_sha256=evidence_hash)
    record = {
        "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
        "record_version": "v100",
        "decision_id": "SG-OWNER-TEST-" + uuid.uuid4().hex,
        "decision_type": dtype,
        "decision": decision,
        "owner": {"full_identity": registry.OWNER, "stable_owner_identifier": registry.OWNER,
                  "role": "SYSTEM_OWNER under adopted charter SHA-256 " + registry.CHARTER,
                  "authority": "sole owner fixture authorization"},
        "decided_at_utc": "2026-10-27T00:00:00Z",
        "rationale": "isolated fixture owner decision only",
        "scope": scope,
        "record_sha256": None,
    }
    record["record_sha256"] = registry.digest(record)
    path = repo_fixture / f"decision-{operation}.json"
    path.write_bytes(registry.canonical(record) + b"\n")
    return path


def _apply(repo_fixture: Path, root: Path, op: str, path: Path, **kwargs):
    return registry.append_decision(op, root, path, repo=ROOT, **kwargs)


def test_fixed_deferral_then_policy_source_and_exception_order():
    repo_fixture, root = _roots()
    initial = registry.verify_registry(root, repo=ROOT)
    assert initial["event_count"] == 18
    assert initial["active_gate"] == registry.GATE_DEFERRAL
    expected = [
        ("defer-journal", 24, registry.GATE_POLICY),
        ("accept-exception-policy", 30, registry.GATE_SOURCE),
        ("qualify-exception-source", 36, registry.GATE_EXCEPTION),
        ("authorize-june27-exception", 42, registry.GATE_ADMISSION),
    ]
    for op, count, next_gate in expected:
        decision = _decision(repo_fixture, root, op)
        proc = subprocess.run([str(PYTHON), "-B", "-m",
            "tools.workflow.governance.signalforge_admin_registry_successor_v102", op,
            "--repo", str(ROOT), "--registry", str(root), "--decision", str(decision)],
            cwd=ROOT, text=True, encoding="utf-8", capture_output=True, timeout=30)
        assert proc.returncode == 0, proc.stderr + proc.stdout
        result = json.loads(proc.stdout)
        assert result["event_count"] == count
        assert result["active_gate"] == next_gate
    state = registry.verify_registry(root, repo=ROOT)
    assert state["event_count"] == 42
    assert state["deferred_not_accepted"] is True
    assert not any(e.get("gate_id") == registry.GATE_DEFERRAL and e.get("event_type") == "MARK_ACCEPTED"
                   for e in state["events"])
    source = ROOT / "workflow/governance/decision_registry_v100"
    assert all((root / p.name).read_bytes() == p.read_bytes() for p in source.glob("*.json"))


@pytest.mark.parametrize("op", ["accept-exception-policy", "qualify-exception-source",
                                "authorize-june27-exception"])
def test_gate_skip_rejected(op):
    repo_fixture, root = _roots()
    decision = _decision(repo_fixture, root, op)
    with pytest.raises(registry.RegistrySuccessorError, match="DECISION_GATE_NOT_ACTIVE"):
        _apply(repo_fixture, root, op, decision)
    assert registry.verify_registry(root, repo=ROOT)["event_count"] == 18


def test_owner_head_and_evidence_mismatch_fail_closed():
    repo_fixture, root = _roots()
    decision_path = _decision(repo_fixture, root, "defer-journal")
    record = json.loads(decision_path.read_text())
    record["owner"]["full_identity"] = "Not the owner"
    record["record_sha256"] = None
    record["record_sha256"] = registry.digest(record)
    decision_path.write_bytes(registry.canonical(record) + b"\n")
    with pytest.raises(registry.RegistrySuccessorError, match="OWNER_DECISION_BINDING_MISMATCH"):
        _apply(repo_fixture, root, "defer-journal", decision_path)

    decision_path = _decision(repo_fixture, root, "defer-journal")
    record = json.loads(decision_path.read_text())
    record["scope"]["registry_head_sha256"] = "0" * 64
    record["record_sha256"] = None
    record["record_sha256"] = registry.digest(record)
    decision_path.write_bytes(registry.canonical(record) + b"\n")
    with pytest.raises(registry.RegistrySuccessorError, match="STALE_REGISTRY_HEAD"):
        _apply(repo_fixture, root, "defer-journal", decision_path)

    decision_path = _decision(repo_fixture, root, "defer-journal")
    record = json.loads(decision_path.read_text())
    evidence_path = ROOT / record["scope"]["evidence"][0]["path"]
    evidence_path.write_bytes(b"changed")
    with pytest.raises(registry.RegistrySuccessorError, match="OWNER_EVIDENCE_HASH_MISMATCH"):
        _apply(repo_fixture, root, "defer-journal", decision_path)


@pytest.mark.parametrize("interrupt_stage", ["after_pending_fsync_19", "after_publish_19"])
def test_interrupted_append_resumes_exactly(interrupt_stage):
    repo_fixture, root = _roots()
    decision = _decision(repo_fixture, root, "defer-journal")
    def interrupt(stage):
        if stage == interrupt_stage:
            raise RuntimeError("injected interruption")
    with pytest.raises(RuntimeError, match="injected interruption"):
        _apply(repo_fixture, root, "defer-journal", decision, inject=interrupt)
    if interrupt_stage == "after_pending_fsync_19":
        with pytest.raises(registry.RegistrySuccessorError, match="PENDING_APPEND_REQUIRES_EXACT_RECOVERY"):
            registry.verify_registry(root, repo=ROOT)
    else:
        visible = registry.verify_registry(root, repo=ROOT)
        assert visible["event_count"] == 19 and visible["pending_write_count"] == 0
    recovered = _apply(repo_fixture, root, "defer-journal", decision)
    assert recovered["event_count"] == 24
    assert recovered["active_gate"] == registry.GATE_POLICY
    assert recovered["pending_write_count"] == 0
    assert _apply(repo_fixture, root, "defer-journal", decision)["event_count"] == 24


def test_corrupt_pending_suffix_and_conflicting_decision_are_rejected():
    repo_fixture, root = _roots()
    decision = _decision(repo_fixture, root, "defer-journal")
    def interrupt(stage):
        if stage == "after_pending_fsync_19":
            raise RuntimeError("stop")
    with pytest.raises(RuntimeError):
        _apply(repo_fixture, root, "defer-journal", decision, inject=interrupt)
    next(root.glob(".pending-*.json")).write_bytes(b"corrupt")
    with pytest.raises(registry.RegistrySuccessorError, match="PENDING_EVENT_NOT_AUTHORIZED_FOR_RECOVERY"):
        _apply(repo_fixture, root, "defer-journal", decision)


def test_concurrent_same_decision_is_idempotent_and_cli_is_real_entrypoint():
    repo_fixture, root = _roots()
    decision = _decision(repo_fixture, root, "defer-journal")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _apply(repo_fixture, root, "defer-journal", decision), range(4)))
    assert all(item["event_count"] == 24 for item in results)
    # A separate fixture exercises the supported Windows module CLI boundary.
    repo2, root2 = _roots()
    decision2 = _decision(repo2, root2, "defer-journal")
    proc = subprocess.run([str(PYTHON), "-B", "-m",
        "tools.workflow.governance.signalforge_admin_registry_successor_v102",
        "defer-journal", "--repo", str(ROOT), "--registry", str(root2),
        "--decision", str(decision2)], cwd=ROOT, text=True, capture_output=True, timeout=30)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert json.loads(proc.stdout)["event_count"] == 24


def test_live_root_requires_explicit_flag_and_wrong_root_is_rejected():
    decision = ROOT / "artifacts/current_run/signalforge_admin_registry_deferral_candidate_v101_owner_acceptance_package.json"
    live_root = ROOT / "workflow/governance/decision_registry_v100"
    with pytest.raises(registry.RegistrySuccessorError, match="EXPLICIT_LIVE_REGISTRY_AUTHORIZATION_REQUIRED"):
        registry.append_decision("defer-journal", live_root, decision, repo=ROOT)
    with pytest.raises(registry.RegistrySuccessorError, match="REGISTRY_ROOT_NOT_CANONICAL_OR_ISOLATED"):
        registry.verify_registry(ROOT / "workflow/governance", repo=ROOT)
