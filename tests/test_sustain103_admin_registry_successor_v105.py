from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import uuid
import zipfile

import pytest

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_admin_registry_successor_v104 as v104
from tools.workflow.governance import signalforge_admin_registry_successor_v105 as v105

REPO = Path(__file__).resolve().parents[1]
CANONICAL = REPO / "workflow/governance/decision_registry_v100"
ISOLATED = REPO / "artifacts/current_run/.isolated"
PREFIX_PROOF = REPO / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/accepted_prefix_physical_proof_v100.json"
PREDECESSOR_ZIP = REPO / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/sustain103_june27_successor_runtime_release_v108.zip"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_json(path, value):
    Path(path).write_bytes(_canonical(value) + b"\n")


def _base_registry(root):
    root.mkdir(parents=True)
    for path in sorted(CANONICAL.glob("*.json")):
        if path.name[:8].isdigit() and int(path.name[:8]) <= 54:
            shutil.copy2(path, root / path.name)
    return {p.name: p.read_bytes() for p in sorted(root.glob("*.json"))}


def _build_case(base_dir):
    base_dir.mkdir(parents=True)
    registry = base_dir / "registry"
    prefix_bytes = _base_registry(registry)
    source_root = base_dir / "runtime"
    source_root.mkdir()
    with zipfile.ZipFile(PREDECESSOR_ZIP) as predecessor_archive:
        for member in predecessor_archive.namelist():
            if not member.startswith("snapshot/"):
                continue
            relative = member[len("snapshot/"):]
            target = source_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(predecessor_archive.read(member))
    runtime = {}
    for source in source_root.rglob("*.py"):
        runtime[source.relative_to(source_root).as_posix()] = _sha(source)
    runtime_path = source_root / "runtime_probe.py"
    runtime_path.write_text("VALUE = 'frozen-runtime-probe'\n", encoding="utf-8")
    runtime[runtime_path.relative_to(source_root).as_posix()] = _sha(runtime_path)
    proof = PREFIX_PROOF
    predecessor = PREDECESSOR_ZIP
    evidence_dir = base_dir / "evidence"
    evidence_dir.mkdir()
    release = {
        "format": "SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V109",
        "release_id": "sustain103-june27-successor-runtime-v109",
        "release_number": 109,
        "historical_source_map_sha256": v105.SOURCE_MAP_SHA256,
        "scope": {"batch_id": v105.BATCH_ID, "dates": [v105.DATE], "max_dates": 1,
            "exception_attempt_id": v105.EXCEPTION_ATTEMPT_ID,
            "original_failed_attempt_id": v105.ORIGINAL_ATTEMPT_ID, "stop_before": "2023-06-28"},
        "accepted_prefix": {"proof_sha256": v105.PREFIX_PROOF_SHA256,
            "accepted_date_count": 443, "source_identity_count": 73,
            "through": "2023-06-26", "successor_owns_outputs": False},
        "predecessor_release": {"release_zip_sha256": v105.V108_ZIP_SHA256},
        "runtime_sources": runtime,
    }
    release_path = evidence_dir / "release_manifest_v109.json"
    _write_json(release_path, release)
    inventory = {"format": "SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V109",
        "source_count": len(runtime), "sources": [{"path": k, "sha256": v} for k, v in sorted(runtime.items())]}
    inventory_path = evidence_dir / "source_inventory_v109.json"
    _write_json(inventory_path, inventory)
    guide_path = evidence_dir / "RECOVERY.md"
    guide_path.write_text("max-dates 1; stop before June 28; does not authorize production.\n", encoding="utf-8")

    members = {
        "release/release_manifest_v109.json": release_path.read_bytes(),
        "release/source_inventory_v109.json": inventory_path.read_bytes(),
        "release/accepted_prefix_physical_proof_v100.json": proof.read_bytes(),
        "release/RECOVERY.md": guide_path.read_bytes(),
        "predecessor/v108.zip": predecessor.read_bytes(),
    }
    for relative in sorted(runtime):
        members["snapshot/" + relative] = (source_root / relative).read_bytes()
    package_manifest = {"format": "SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V109",
        "release_manifest_sha256": _sha(release_path),
        "payload_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in sorted(members.items())}}
    package_manifest_path = evidence_dir / "package_manifest.json"
    _write_json(package_manifest_path, package_manifest)
    zip_path = evidence_dir / "release_v109.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(members.items()):
            archive.writestr(name, data)
        archive.writestr("package_manifest.json", package_manifest_path.read_bytes())
    report = {"release_manifest_sha256": _sha(release_path), "release_package_sha256": _sha(zip_path),
        "result": "PASS_ISOLATED_SUCCESSOR_RELEASE", "expected_tests": 1, "passed": 1, "failed": 0}
    report_path = evidence_dir / "validation_report.json"
    _write_json(report_path, report)
    refs = {
        "release_zip": zip_path, "release_manifest": release_path,
        "package_manifest": package_manifest_path, "source_inventory": inventory_path,
        "validation_report": report_path, "accepted_prefix_proof": proof,
        "predecessor_release_zip": predecessor, "release_guide": guide_path,
    }
    refs = {key: {"path": path.resolve().relative_to(REPO).as_posix(), "sha256": _sha(path)}
            for key, path in refs.items()}
    scope = {
        "operation": "QUALIFY_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE",
        "scope_class": "ADMINISTRATIVE_ONLY", "gate_id": v105.GATE,
        "parent_gate_id": v105.PARENT_GATE, "next_admin_gate": v105.NEXT_GATE,
        "registry_sequence": 54, "registry_head_sha256": v105.BASE_HEAD,
        "release_number": 109, "release_id": "sustain103-june27-successor-runtime-v109",
        "batch_id": v105.BATCH_ID, "dates": [v105.DATE], "max_dates": 1,
        "exception_attempt_id": v105.EXCEPTION_ATTEMPT_ID,
        "original_failed_attempt_id": v105.ORIGINAL_ATTEMPT_ID,
        "effective_historical_source_map_sha256": v105.SOURCE_MAP_SHA256,
        "accepted_prefix_proof_sha256": v105.PREFIX_PROOF_SHA256,
        "production_authority_granted": False, "live_production_authorized": False,
        "permit_issuance_authorized": False, "lease_activation_authorized": False,
        "reconstruction_authorized": False, "evidence_sha256": refs,
        "fixture_only": True,
        "release_package_sha256": refs["release_zip"]["sha256"],
        "release_manifest_sha256": refs["release_manifest"]["sha256"],
        "package_manifest_sha256": refs["package_manifest"]["sha256"],
        "source_inventory_sha256": refs["source_inventory"]["sha256"],
        "validation_report_sha256": refs["validation_report"]["sha256"],
    }
    decision = {"record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
        "decision_id": "SG-OWNER-SOURCEQUAL-SUSTAIN103-JUNE27-RELEASE-20261028T235959Z-ABCDEF012345",
        "decision_type": "SOURCE_QUALIFICATION", "decision": "APPROVE",
        "decided_at_utc": "2026-10-28T23:59:59Z",
        "owner": {"full_identity": v105.OWNER, "stable_owner_identifier": v105.OWNER,
            "role": "SignalForge Single-Owner Governance Charter c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f",
            "authority": "Isolated fixture only"},
        "scope": scope, "record_sha256": None}
    decision["record_sha256"] = v105.digest(decision)
    decision_path = base_dir / "owner_decision_fixture.json"
    _write_json(decision_path, decision)
    return {"root": base_dir, "registry": registry, "source_root": source_root,
        "decision": decision_path, "prefix_bytes": prefix_bytes, "zip": zip_path,
        "release": release, "evidence_dir": evidence_dir}


@pytest.fixture
def case():
    ISOLATED.mkdir(parents=True, exist_ok=True)
    path = ISOLATED / ("v105_registry_test_" + uuid.uuid4().hex)
    data = _build_case(path)
    try:
        yield data
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _append(case, **kwargs):
    return v105.qualify_successor_release(case["registry"], case["decision"], repo=REPO,
        source_root=case["source_root"], **kwargs)


def test_appends_release_after_54_without_changing_prefix_and_is_idempotent(case):
    result = _append(case)
    assert result["status"] == "APPENDED"
    assert result["event_count"] == 60
    assert result["pending_write_count"] == 0
    verified = v105.verify_registry(case["registry"], repo=REPO, source_root=case["source_root"])
    assert verified["event_count"] == 60
    assert verified["head_sha256"] == result["head_sha256"]
    assert verified["release_accepted"] is True
    assert {p.name: p.read_bytes() for p in case["registry"].glob("*.json")} .items() >= case["prefix_bytes"].items()
    assert _append(case)["status"] == "ALREADY_APPENDED"
    assert len(list(case["registry"].glob("*.json"))) == 60


@pytest.mark.parametrize("interrupt_stage", ["after_pending_fsync_55", "after_publish_55"])
def test_interrupted_append_recovers_exact_pending_event(case, interrupt_stage):
    def inject(stage):
        if stage == interrupt_stage:
            raise RuntimeError("injected interruption")
    with pytest.raises(RuntimeError, match="injected interruption"):
        _append(case, inject=inject)
    with pytest.raises(v105.RegistryV105Blocked):
        v105.verify_registry(case["registry"], repo=REPO, source_root=case["source_root"])
    recovered = _append(case)
    assert recovered["status"] == "APPENDED"
    assert recovered["event_count"] == 60 and recovered["pending_write_count"] == 0


@pytest.mark.parametrize("mutation", ["wrong_owner", "stale_head", "wrong_scope"])
def test_rejects_owner_scope_and_stale_head(case, mutation):
    record = json.loads(case["decision"].read_text(encoding="utf-8"))
    if mutation == "wrong_owner":
        record["owner"]["full_identity"] = "Not the System Owner"
    elif mutation == "stale_head":
        record["scope"]["registry_head_sha256"] = "0" * 64
    else:
        record["scope"]["dates"] = ["2023-06-28"]
    record["record_sha256"] = None
    record["record_sha256"] = v105.digest(record)
    _write_json(case["decision"], record)
    with pytest.raises(v105.RegistryV105Blocked):
        _append(case)
    assert len(list(case["registry"].glob("*.json"))) == 54


def test_rejects_corrupt_package_and_changed_runtime_source(case):
    source = case["source_root"] / "runtime_probe.py"
    source.write_text("VALUE = 'changed-after-freeze'\n", encoding="utf-8")
    with pytest.raises(v105.RegistryV105Blocked, match="RELEASE_SOURCE_HASH_MISMATCH"):
        _append(case)
    assert len(list(case["registry"].glob("*.json"))) == 54


def test_rejects_wrong_physical_release_digest(case):
    case["zip"].write_bytes(case["zip"].read_bytes() + b"changed-after-review")
    with pytest.raises(v105.RegistryV105Blocked, match="RELEASE_EVIDENCE_HASH_MISMATCH:release_zip"):
        _append(case)
    assert len(list(case["registry"].glob("*.json"))) == 54


def test_live_append_requires_explicit_live_authorization_and_is_not_invoked(case):
    with pytest.raises(v105.RegistryV105Blocked, match="EXPLICIT_LIVE_REGISTRY_AUTHORIZATION_REQUIRED"):
        v105.qualify_successor_release(CANONICAL, case["decision"], repo=REPO,
            source_root=case["source_root"], live_authorized=False)

