from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone

import pytest

from tools.workflow.governance import signalforge_admin_registry_successor_v105 as registry_v105
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as controller
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v109 as resolver
from tools.workflow.historical_replay import sustain103_inherited_certificate_resolution_candidate_v100 as certs

REPO = Path(__file__).resolve().parents[1]
CANONICAL_REGISTRY = REPO / "workflow/governance/decision_registry_v100"
ISOLATED_ROOT = REPO / "artifacts/current_run/.isolated"
PREFIX_PROOF = REPO / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/accepted_prefix_physical_proof_v100.json"
TERMINALS = [REPO / "artifacts/current_run/terminal_output" / name
             for name in ("compact_result.txt", "errors.txt", "run_console.txt")]


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _write_json(path, value):
    Path(path).write_bytes(_canonical(value) + b"\n")


class _ReadOnlyGovernance:
    """Read-only access to live snapshot/capacity methods; every mutator fails."""
    def __init__(self, target):
        self._target = target
        self.root = target.root
        self.policy = target.policy
        self.fixture_mode = target.fixture_mode
    def snapshot(self):
        return self._target.snapshot()
    def _required(self, snapshot, *, extra=0):
        return self._target._required(snapshot, extra=extra)
    def _free(self):
        return self._target._free()
    def __getattr__(self, name):
        raise AssertionError("write denied by isolated preflight harness: " + name)


def _copy_prefix(destination):
    destination.mkdir(parents=True)
    for path in sorted(CANONICAL_REGISTRY.glob("*.json")):
        if path.name[:8].isdigit() and int(path.name[:8]) <= 54:
            shutil.copy2(path, destination / path.name)
    return {p.name: p.read_bytes() for p in sorted(destination.glob("*.json"))}


@pytest.mark.skipif(not os.environ.get("SUSTAIN103_V109_CANDIDATE_DIR"),
                    reason="run after the candidate ZIP and core validation report are frozen")
def test_frozen_candidate_registry_resolver_and_actual_preflight_rehearsal():
    package_dir = Path(os.environ["SUSTAIN103_V109_CANDIDATE_DIR"]).resolve()
    zip_path = package_dir / "sustain103_june27_successor_runtime_release_v109.zip"
    manifest_path = package_dir / "release_manifest_v109.json"
    package_manifest_path = package_dir / "package_manifest.json"
    inventory_path = package_dir / "source_inventory_v109.json"
    validation_path = package_dir / "validation_report.json"
    guide_path = package_dir / "RECOVERY.md"
    prefix_proof = PREFIX_PROOF
    predecessor_zip = REPO / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/sustain103_june27_successor_runtime_release_v108.zip"
    evidence_paths = {
        "release_zip": zip_path, "release_manifest": manifest_path,
        "package_manifest": package_manifest_path, "source_inventory": inventory_path,
        "validation_report": validation_path, "accepted_prefix_proof": prefix_proof,
        "predecessor_release_zip": predecessor_zip, "release_guide": guide_path,
    }
    release = json.loads(manifest_path.read_text(encoding="utf-8"))
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    package_manifest = json.loads(package_manifest_path.read_text(encoding="utf-8"))
    assert package_manifest["release_manifest_sha256"] == _sha(manifest_path)
    assert release["historical_source_map_sha256"] == registry_v105.SOURCE_MAP_SHA256
    assert release["accepted_prefix"]["proof_sha256"] == registry_v105.PREFIX_PROOF_SHA256
    assert release["accepted_prefix"]["successor_owns_outputs"] is False

    ISOLATED_ROOT.mkdir(parents=True, exist_ok=True)
    work = ISOLATED_ROOT / ("v109_acceptance_rehearsal_" + uuid.uuid4().hex)
    work.mkdir()
    try:
        registry = work / "registry"
        original_prefix = _copy_prefix(registry)
        source_root = work / "source"
        source_root.mkdir()
        with __import__("zipfile").ZipFile(zip_path) as archive:
            for name in archive.namelist():
                if not name.startswith("snapshot/"):
                    continue
                relative = name[len("snapshot/"):]
                target = source_root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))
        for row in inventory["sources"]:
            source = source_root / row["path"]
            assert source.is_file() and _sha(source) == row["sha256"]
        runtime = release["runtime_sources"]
        assert {r["path"]: r["sha256"] for r in inventory["sources"]} == runtime

        refs = {name: {"path": path.resolve().relative_to(REPO).as_posix(), "sha256": _sha(path)}
                for name, path in evidence_paths.items()}
        prior = registry_v105.verify_registry(registry, repo=REPO, source_root=source_root)
        assert prior["event_count"] == 54 and prior["head_sha256"] == registry_v105.BASE_HEAD
        decision_scope = {
            "operation": "QUALIFY_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE",
            "scope_class": "ADMINISTRATIVE_ONLY", "gate_id": registry_v105.GATE,
            "parent_gate_id": registry_v105.PARENT_GATE, "next_admin_gate": registry_v105.NEXT_GATE,
            "registry_sequence": 54, "registry_head_sha256": prior["head_sha256"],
            "release_number": release["release_number"], "release_id": release["release_id"],
            "batch_id": registry_v105.BATCH_ID, "dates": [registry_v105.DATE], "max_dates": 1,
            "exception_attempt_id": registry_v105.EXCEPTION_ATTEMPT_ID,
            "original_failed_attempt_id": registry_v105.ORIGINAL_ATTEMPT_ID,
            "effective_historical_source_map_sha256": registry_v105.SOURCE_MAP_SHA256,
            "accepted_prefix_proof_sha256": registry_v105.PREFIX_PROOF_SHA256,
            "production_authority_granted": False, "live_production_authorized": False,
            "permit_issuance_authorized": False, "lease_activation_authorized": False,
            "reconstruction_authorized": False, "fixture_only": True,
            "evidence_sha256": refs,
            "release_package_sha256": refs["release_zip"]["sha256"],
            "release_manifest_sha256": refs["release_manifest"]["sha256"],
            "package_manifest_sha256": refs["package_manifest"]["sha256"],
            "source_inventory_sha256": refs["source_inventory"]["sha256"],
            "validation_report_sha256": refs["validation_report"]["sha256"],
        }
        now = datetime.now(timezone.utc)
        decision = {"record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
            "decision_id": "SG-OWNER-SOURCEQUAL-SUSTAIN103-JUNE27-RELEASE-" +
                now.strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:12].upper(),
            "decision_type": "SOURCE_QUALIFICATION", "decision": "APPROVE",
            "decided_at_utc": now.isoformat().replace("+00:00", "Z"),
            "owner": {"full_identity": registry_v105.OWNER,
                "stable_owner_identifier": registry_v105.OWNER,
                "role": "SignalForge Single-Owner Governance Charter " + registry_v105.CHARTER,
                "authority": "Fixture-only rehearsal; not an owner approval"},
            "scope": decision_scope, "record_sha256": None}
        decision["record_sha256"] = _digest(decision)
        decision_path = work / "fixture_owner_decision.json"
        _write_json(decision_path, decision)
        appended = registry_v105.qualify_successor_release(registry, decision_path,
            repo=REPO, source_root=source_root)
        assert appended["status"] == "APPENDED" and appended["event_count"] == 60
        for name, raw in original_prefix.items():
            assert (registry / name).read_bytes() == raw
        checked = registry_v105.verify_registry(registry, repo=REPO, source_root=source_root)
        assert checked["event_count"] == 60 and checked["pending_write_count"] == 0

        source_map = resolver.effective_source_map(registry_root=registry, repo=REPO,
                                                    source_root=source_root)
        assert source_map["effective_map_sha256"] == registry_v105.SOURCE_MAP_SHA256
        assert source_map["successor_release_id"] == release["release_id"]
        resolver.bind_qualification_context(source_map, registry_root=registry, repo=REPO,
            source_root=source_root, batch_id=registry_v105.BATCH_ID, max_dates=1)
        saved_target = json.loads((REPO / "artifacts/current_run/sustain103_june27_precanary_qualification_v100/read_only_qualification_result_v100.json").read_text(encoding="utf-8-sig"))
        assert resolver.qualification("2023-06-27") == saved_target["qualification_payload_hashes"]

        # Invoke actual v101 main() and argparse in a fresh .venv subprocess.
        # Only the mutator facade, output root, and terminal writer are isolated.
        storage = controller.state_governance()
        before = _digest(storage.snapshot())
        terminal_before = {str(p): _sha(p) for p in TERMINALS if p.is_file()}
        isolated_out = work / "controller-output"
        runner = work / "run_actual_v101_main.py"
        runner.write_text('''from pathlib import Path
import hashlib, json, sys
root = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(root))
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as c
out = Path(sys.argv.pop(1))
c.OUT = out
state = c.state_governance()
def canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
def digest(x): return hashlib.sha256(canon(x)).hexdigest()
before = digest(state.snapshot())
class ReadOnly:
    def __init__(self, target): self.target=target; self.root=target.root; self.policy=target.policy; self.fixture_mode=target.fixture_mode
    def snapshot(self): return self.target.snapshot()
    def _required(self, snapshot, *, extra=0): return self.target._required(snapshot, extra=extra)
    def _free(self): return self.target._free()
    def __getattr__(self, name): raise AssertionError("write denied: "+name)
c.state_governance = lambda: ReadOnly(state)
def terminal(m, failure=None):
    print(json.dumps({"manifest":m,"failure":failure,"governance_before":before,"governance_after":digest(state.snapshot())}, sort_keys=True))
    return 0 if m.get("phase")=="PREFLIGHT_READY" and failure is None else 1
c.terminal = terminal
raise SystemExit(c.main())
''', encoding="utf-8")
        completed = subprocess.run([sys.executable, "-B", str(runner), str(REPO), str(isolated_out),
            "--preflight", "--batch-id", registry_v105.BATCH_ID,
            "--max-dates", "1", "--registry", str(registry)],
            cwd=REPO, text=True, capture_output=True, check=False)
        assert completed.returncode == 0, completed.stdout + completed.stderr
        cli = json.loads(completed.stdout.strip().splitlines()[-1])
        result = cli["manifest"]
        assert cli["failure"] is None and cli["governance_before"] == cli["governance_after"] == before
        assert result["phase"] == "PREFLIGHT_READY"
        assert result["selected_dates"] == ["2023-06-27"]
        assert result["plan"]["limit"] == 1 and result["blockers"] == []
        assert result["recovery_executed"] is False and result["lease"] is None
        assert result["capacity"]["capacity_passed"] is True
        assert result["accepted_date_count"] >= 443
        assert (isolated_out / "batches" / registry_v105.BATCH_ID / "batch_manifest.json").is_file()
        assert _digest(storage.snapshot()) == before
        after_registry = {p.name: p.read_bytes() for p in registry.glob("*.json")}
        assert all(after_registry.get(name) == raw for name, raw in original_prefix.items())
        terminal_after = {str(p): _sha(p) for p in TERMINALS if p.is_file()}
        assert terminal_after == terminal_before
        rehearsal = {"decision": "ISOLATED_V109_SUCCESSOR_ACCEPTANCE_AND_PREFLIGHT_REHEARSAL_PASSED",
            "fixture_owner_decision_only": True, "registry_sequence": checked["event_count"],
            "registry_head_sha256": checked["head_sha256"], "historical_source_map_sha256": source_map["effective_map_sha256"],
            "accepted_prefix_date_count": 443, "preflight_accepted_date_count": result["accepted_date_count"],
            "selected_dates": result["selected_dates"], "preflight_phase": result["phase"],
            "preflight_plan_sha256": result["plan_sha256"], "capacity": result["capacity"],
            "recovery_executed": False, "lease_created": False, "production_state_mutated": False,
            "governance_snapshot_unchanged": True, "shared_terminal_outputs_unchanged": True,
            "shared_terminal_hashes": terminal_after}
        _write_json(package_dir / "successor_acceptance_rehearsal_v109.json", rehearsal)
        print("V109_ACCEPTANCE_REHEARSAL=" + json.dumps(rehearsal, sort_keys=True))
    finally:
        shutil.rmtree(work, ignore_errors=True)
