from __future__ import annotations

import hashlib
import copy
import json
import os
from pathlib import Path
import sys
import time
import uuid
import zstandard

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as registry
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v104 as one_date
from tools.workflow.historical_replay import sustain103_exceptional_successor_interfaces_v101 as interfaces
from tools.workflow.historical_replay import sustain103_exceptional_successor_fixture_v100 as successor_fixture
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v100 as source_transitions
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v101 as successor_source_transitions
from tools.workflow.historical_replay import production_storage_governed_recovery_lifecycle_v100 as production_lifecycle
from signalforge.runtime.storage_governance_v100 import StorageBlocked
from test_sustain103_exceptional_successor_controller_fixture_v100 import Rehearsal


PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
WRAPPER = r'''import os, sys
from pathlib import Path
ROOT=Path(os.environ['SF_REPO_ROOT']).resolve()
sys.path[:0]=[str(ROOT),str(ROOT/'src'),str(ROOT/'tests')]
from sustain103_exceptional_successor_worker_fixture_v100 import install_worker_fixture
install_worker_fixture(Path(__file__),out=Path(os.environ['SF_FIXTURE_OUT']))
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v104 as adapter
raise SystemExit(adapter.main())
'''


def _write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _history_pins() -> dict[str, str]:
    proof = json.loads((ROOT / successor_fixture.PROOF_RELATIVE).read_text(encoding="utf-8-sig"))
    parent = Path("artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json")
    # The proof carries the accepted plan identity; the immutable parent manifest
    # supplies the original 73-file source map used by the reference validator.
    candidates = [Path("artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json"), parent]
    for path in candidates:
        if path.is_file():
            envelope = json.loads(path.read_text(encoding="utf-8-sig"))
            body = envelope.get("manifest", envelope)
            pins = body.get("plan", {}).get("source_pins")
            if isinstance(pins, dict) and len(pins) == 73:
                return pins
    raise AssertionError("original 73-source parent plan not found")


def _append_test_authorities(case: Rehearsal) -> tuple[Path, dict]:
    repo_fixture, root = registry_test_roots()
    operations = ("defer-journal", "accept-exception-policy", "qualify-exception-source", "authorize-june27-exception")
    decision_paths = {}
    for operation in operations:
        decision = (_source_decision(repo_fixture, root) if operation == "qualify-exception-source"
                    else registry_test_decision(repo_fixture, root, operation))
        registry.append_decision(operation, root, decision, repo=ROOT)
        decision_paths[operation] = decision
    return root, {"repo_fixture": repo_fixture, "decisions": decision_paths}


def _source_decision(repo_fixture: Path, root: Path) -> Path:
    """Isolated registry approval fixture bound to the actual qualified map."""
    path = registry_test_decision(repo_fixture, root, "qualify-exception-source")
    record = json.loads(path.read_text(encoding="utf-8"))
    mapping = source_transitions.effective_source_map()
    map_body = dict(mapping)
    map_body.pop("effective_map_sha256")
    map_evidence = repo_fixture / "effective_source_map_v100.json"
    map_evidence.write_bytes(registry.canonical(map_body))
    evidence_paths = {
        source_transitions.SUCCESSOR_CANDIDATE_ZIP.relative_to(ROOT).as_posix():
            one_date.sha(source_transitions.SUCCESSOR_CANDIDATE_ZIP),
        "artifacts/current_run/sustain103_exceptional_successor_production_qualification_v103/source_inventory_v103.json":
            one_date.sha(ROOT / "artifacts/current_run/sustain103_exceptional_successor_production_qualification_v103/source_inventory_v103.json"),
        map_evidence.relative_to(ROOT).as_posix(): one_date.sha(map_evidence),
        "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268/decision_date=2023-06-27/signalforge_calibrated_forecast_replay_v148.jsonl":
            "c486174f0f5a71ec2195a9744d3646dcc343ecbc02491c3afee0e984da9ac0dd",
        successor_fixture.PROOF_RELATIVE.as_posix(): one_date.sha(ROOT / successor_fixture.PROOF_RELATIVE),
    }
    scope = record["scope"]
    scope["candidate_zip_sha256"] = source_transitions.SUCCESSOR_CANDIDATE_SHA256
    scope["source_inventory_sha256"] = evidence_paths[
        "artifacts/current_run/sustain103_exceptional_successor_production_qualification_v103/source_inventory_v103.json"]
    scope["effective_source_map_sha256"] = mapping["effective_map_sha256"]
    scope["forecast_binding_sha256"] = evidence_paths[
        "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268/decision_date=2023-06-27/signalforge_calibrated_forecast_replay_v148.jsonl"]
    scope["accepted_prefix_proof_sha256"] = evidence_paths[
        successor_fixture.PROOF_RELATIVE.as_posix()]
    scope["source_sha256"] = evidence_paths
    scope["evidence"] = [{"path": name, "sha256": value} for name, value in evidence_paths.items()]
    record["record_sha256"] = None
    record["record_sha256"] = registry.digest(record)
    path.write_bytes(registry.canonical(record) + b"\n")
    return path


def registry_test_roots():
    from test_signalforge_admin_registry_successor_v102 import _roots
    return _roots()


def registry_test_decision(repo_fixture, root, operation):
    from test_signalforge_admin_registry_successor_v102 import _decision
    return _decision(repo_fixture, root, operation)


def _prepare(case: Rehearsal):
    assert Path(sys.executable).resolve() == PYTHON.resolve()
    case.setup()
    # Manifest is in the original controller's artifact boundary. Storage state,
    # worker identities, and synthetic outputs remain under the isolated fixture.
    case.out = ROOT / "artifacts/current_run/.isolated" / ("j27-one-date-" + uuid.uuid4().hex[:10])
    case.out.mkdir(parents=True)
    registry_root, authority_fixture = _append_test_authorities(case)
    pins = _history_pins()
    prefix_path = case.root / "lineage/accepted_prefix_reference_v101.json"
    prefix = interfaces.create_prefix_reference(repo_root=ROOT, proof_path=ROOT / successor_fixture.PROOF_RELATIVE,
        source_pins=pins, storage_state_path=ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
        destination=prefix_path, fixture_root=case.root)

    path, manifest, plan = case._plan(batch_id="j27_one_fixture", dates=[one_date.DATE],
        run_id="june27-one-date-fixture-" + uuid.uuid4().hex[:8],
        lineage={"kind": "STANDARD_V103_PERMIT"})
    wrapper = case.root / "one_date_v104_wrapper.py"
    _write(wrapper, WRAPPER.encode("ascii"))
    permit = plan["permit"]
    exception_owner = authority_fixture["decisions"]["authorize-june27-exception"]
    exception_decision = json.loads(exception_owner.read_text(encoding="utf-8"))
    event = next(row for row in registry.verify_registry(registry_root, repo=ROOT)["events"]
                 if row.get("gate_id") == registry.GATE_EXCEPTION and row.get("event_type") == "OWNER_DECISION")
    permit.update({
        "controller_sha256": one_date.sha(wrapper),
        "controller_path": str(wrapper.resolve()),
        "lineage_kind": "JUNE27_EXCEPTIONAL_SUCCESSOR_CANARY",
        "dates": [one_date.DATE], "max_attempts": 1, "retry_dates": [],
        "parent_plan_sha256": one_date.PARENT_PLAN_SHA256,
        "source_binding_count": 73,
        "source_bindings_sha256": one_date.SOURCE_BINDINGS_SHA256,
        "historical_source_bindings": pins,
        "effective_source_map_sha256": one_date.EFFECTIVE_SOURCE_MAP_SHA256,
        "prefix_proof_sha256": one_date.PREFIX_PROOF_SHA256,
        "prefix_reference_sha256": prefix["sha256"],
        "prefix_reference_path": str(prefix_path.resolve()),
        "original_failed_attempt_id": one_date.ORIGINAL_ATTEMPT_ID,
        "original_failed_lease_id": one_date.ORIGINAL_LEASE_ID,
        "original_attempt_history": {"attempt_id": one_date.ORIGINAL_ATTEMPT_ID, "attempts": 1,
            "state": "FAILED_BLOCKED", "max_attempts": 1, "retry_dates": []},
        "exception_attempt_id": exception_decision["scope"]["exception_attempt_id"],
        "exceptional_owner_decision_sha256": exception_decision["record_sha256"],
        "exceptional_decision_event_sha256": event["record_sha256"],
        "governance_context": {"authorization_path": "", "registry_root": str(registry_root.resolve()),
            "prefix_reference_path": str(prefix_path.resolve())},
    })
    plan["source_pins"] = {relative: one_date.sha(ROOT / relative)
                            for relative in one_date.REQUIRED_EXECUTION_SOURCES}
    plan["permit_sha256"] = one_date.digest(permit)
    manifest["plan_sha256"] = one_date.digest(plan)
    manifest["plan"] = plan

    authorization = case.root / "live_continuation_fixture_authorization.json"
    auth = {"record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION", "record_version": "v100",
        "decision_id": "SG-OWNER-TEST-LIVE-" + uuid.uuid4().hex,
        "owner": {"full_identity": registry.OWNER, "stable_owner_identifier": registry.OWNER,
            "role": "SYSTEM_OWNER under adopted charter SHA-256 " + registry.CHARTER,
            "authority": "fixture only"},
        "decision_type": "LIVE_PRODUCTION_CONTINUATION", "decision": "APPROVE",
        "decided_at_utc": "2026-10-27T00:00:00Z", "rationale": "isolated fixture only",
        "scope": {"operation": "RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY",
            "scope_class": "LIVE_PRODUCTION_ONLY", "production_authority_granted": True,
            "dates": [one_date.DATE], "fixture_only": True,
            "exceptional_decision_event_sha256": event["record_sha256"],
            "prefix_reference_sha256": prefix["sha256"],
            "effective_source_map_sha256": one_date.EFFECTIVE_SOURCE_MAP_SHA256,
            "plan_sha256": "", "permit_sha256": ""},
        "record_sha256": None}
    permit["governance_context"]["authorization_path"] = str(authorization.resolve())
    plan["permit_sha256"] = one_date.digest(permit)
    manifest["plan_sha256"] = one_date.digest(plan)
    # Authorization binds the final manifest plan and permit; regenerate after
    # the absolute authorization path enters the permit.
    auth["scope"]["plan_sha256"] = manifest["plan_sha256"]
    auth["scope"]["permit_sha256"] = one_date.digest(permit)
    auth["record_sha256"] = None
    auth["record_sha256"] = one_date.digest(auth)
    _write(authorization, one_date.canonical(auth) + b"\n")
    raw = one_date.canonical({"manifest": manifest, "sha256": one_date.digest(manifest)}) + b"\n"
    path.write_bytes(raw)
    case._v104 = {"path": path, "manifest": manifest, "plan": plan, "wrapper": wrapper,
        "authorization": authorization, "registry": registry_root, "prefix": prefix_path,
        "authority_fixture": authority_fixture}
    return case


def _env(case: Rehearsal):
    return {**os.environ, "SF_REPO_ROOT": str(ROOT), "SF_FIXTURE_STATE": str(case.state),
        "SF_FIXTURE_OUT": str(case.out), "SF_FIXTURE_IDENTITY_DIR": str(case.identity_dir),
        "SF_EXCEPTIONAL_ATTEMPT_ID": case._v104["manifest"]["plan"]["permit"]["exception_attempt_id"],
        "SF_EXCEPTIONAL_PARENT_ATTEMPT": exception.FAILED_ATTEMPT_ID}


def test_v104_actual_windows_controller_worker_path_is_hard_bounded_to_june27():
    case = _prepare(Rehearsal())
    value = case._v104
    before = case.protected_live_hashes.copy()
    original = copy.deepcopy(value["manifest"])
    with pytest.raises(one_date.OneDateBlocked, match="EXPLICIT_LIVE_CONTINUATION_FLAG_REQUIRED"):
        one_date.execute_one_date(manifest_path=value["path"], plan_sha256=original["plan_sha256"],
            authorization_path=value["authorization"], registry_root=value["registry"],
            prefix_reference_path=value["prefix"], repo=ROOT, live_authorized=False,
            controller_script=value["wrapper"], env=_env(case))

    # Negative cases stop in the parent preflight, before any controller or
    # worker process can mutate the fixture admission state.
    for mutate, expected in (
        (lambda m: (m["plan"].update(dates=[one_date.DATE, "2023-06-28"], limit=2),
                    m["plan"]["permit"].update(dates=[one_date.DATE, "2023-06-28"])),
         "HARD_JUNE27_ONLY_PLAN_OR_PERMIT_REQUIRED"),
        (lambda m: m["plan"]["permit"].update(expires_epoch=1), "CANARY_PERMIT_BINDINGS_INVALID"),
        (lambda m: m["plan"]["permit"].update(source_bindings_sha256="0" * 64), "CANARY_PERMIT_BINDINGS_INVALID"),
        (lambda m: m["plan"]["source_pins"].update({
            "tools/workflow/historical_replay/sustain103_qualified_source_transition_resolver_v101.py": "0" * 64}),
         "SOURCE_BINDING_MISMATCH"),
    ):
        changed = copy.deepcopy(original)
        mutate(changed)
        changed["plan"]["permit_sha256"] = one_date.digest(changed["plan"]["permit"])
        changed["plan_sha256"] = one_date.digest(changed["plan"])
        value["path"].write_bytes(one_date.canonical({"manifest": changed,
            "sha256": one_date.digest(changed)}) + b"\n")
        with pytest.raises(one_date.OneDateBlocked, match=expected):
            one_date.validate_one_date_manifest(manifest_path=value["path"],
                plan_sha256=changed["plan_sha256"], authorization_path=value["authorization"],
                registry_root=value["registry"], prefix_reference_path=value["prefix"], repo=ROOT)

    value["path"].write_bytes(one_date.canonical({"manifest": original,
        "sha256": one_date.digest(original)}) + b"\n")
    command = [str(PYTHON), "-B", str(value["wrapper"]), "execute", "--repo", str(ROOT),
        "--batch", str(value["path"]), "--plan-sha256", original["plan_sha256"],
        "--authorization", str(value["authorization"]), "--registry", str(value["registry"]),
        "--prefix-reference", str(value["prefix"]), "--live-authorized"]
    proc = __import__("subprocess").run(command, cwd=ROOT, env=_env(case), text=True,
        encoding="utf-8", stdout=__import__("subprocess").PIPE,
        stderr=__import__("subprocess").STDOUT, timeout=300)
    assert proc.returncode == 0, proc.stdout[-5000:]
    result = json.loads(proc.stdout.splitlines()[-1])
    assert result["returncode"] == 0, result["controller_output"]
    assert result["completed_dates"] == [one_date.DATE]
    completed = json.loads(value["path"].read_text(encoding="utf-8"))["manifest"]
    assert completed["phase"] == "COMPLETE" and set(completed["completed"]) == {one_date.DATE}
    lease = case.g.snapshot()["leases"][completed["lease"]]
    assert set(lease["accounting"]) == {one_date.DATE}
    assert lease["dates"][one_date.DATE]["attempt_id"] == value["manifest"]["plan"]["permit"]["exception_attempt_id"]
    receipt = Path(completed["completed"][one_date.DATE]["bundle"]) / "acceptance_receipt.json"
    receipt_doc = json.loads(receipt.read_text(encoding="utf-8"))
    assert receipt_doc["fixture_only"] is True
    assert receipt_doc["decision_date"] == one_date.DATE
    assert one_date.DATE not in lease["permit"]["dates"][1:]
    assert set(lease["accounting"]).isdisjoint(
        json.loads(value["prefix"].read_text())["prefix_reference"]["accepted_dates"])
    assert one_date.sha(receipt) == completed["completed"][one_date.DATE]["receipt_sha256"]
    worker_meta = receipt_doc["artifacts"]["worker/worker_result_production_v100.json"]
    archive = receipt.parent / worker_meta["physical_archive"]
    with archive.open("rb") as stream:
        with zstandard.ZstdDecompressor().stream_reader(stream) as decoded:
            worker = json.loads(decoded.read())
    assert worker["worker_process_identity"] == worker["registered_worker_identity"]
    assert worker["worker_process_identity"]["pid"] != os.getpid()
    assert worker["controller_process_identity"] == lease["owner"]
    assert Path(worker["python_executable"]).resolve() == PYTHON.resolve()
    assert Path(worker["zstandard_module"]).resolve().is_relative_to((ROOT / ".venv").resolve())
    protected_paths = {
        "parent": ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
        "batch": ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/sustain103_0056/batch_manifest.json",
        "admission": ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
        "checkpoint": ROOT / "artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0056/recovery_ledger_v100.json",
        "stop": ROOT / "artifacts/storage_governance/3638523009/stop_2b50fecb_1457c367.json",
    }
    proof = json.loads((ROOT / successor_fixture.PROOF_RELATIVE).read_text(encoding="utf-8-sig"))
    june26 = next(row for row in proof["entries"] if row["date"] == "2023-06-26")
    protected_paths["june26_receipt"] = Path(june26["receipt_path"])
    assert {name: one_date.sha(path) for name, path in protected_paths.items()} == before


def test_v104_prepare_cli_emits_only_candidate_manifest_and_prefix_references():
    case = Rehearsal(); case.setup()
    case.out = ROOT / "artifacts/current_run/.isolated" / ("j27-prepare-" + uuid.uuid4().hex[:10])
    case.out.mkdir(parents=True)
    registry_root, _authority_fixture = _append_test_authorities(case)
    source, manifest, _plan = case._plan(batch_id="j27_prepare", dates=[one_date.DATE],
        run_id="june27-prepare-fixture-" + uuid.uuid4().hex[:8],
        lineage={"kind": "STANDARD_V103_PERMIT"})
    original_hash = one_date.sha(source)
    wrapper = case.root / "prepare_wrapper.py"
    _write(wrapper, WRAPPER.encode("ascii"))
    env = {**os.environ, "SF_REPO_ROOT": str(ROOT), "SF_FIXTURE_STATE": str(case.state),
           "SF_FIXTURE_OUT": str(case.out), "SF_FIXTURE_IDENTITY_DIR": str(case.identity_dir)}
    proc = __import__("subprocess").run([str(PYTHON), "-B", str(wrapper), "prepare",
        "--repo", str(ROOT), "--batch", str(source), "--registry", str(registry_root),
        "--state", str(ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json")],
        cwd=ROOT, env=env, text=True, encoding="utf-8",
        stdout=__import__("subprocess").PIPE, stderr=__import__("subprocess").STDOUT, timeout=120)
    assert proc.returncode == 0, proc.stdout[-5000:]
    result = json.loads(proc.stdout.splitlines()[-1])
    assert result["decision"] == "JUNE27_ONE_DATE_CANDIDATE_PREPARED_NOT_AUTHORIZED"
    assert result["date_scope"] == [one_date.DATE]
    assert result["lease_created"] is result["worker_launched"] is False
    assert result["historical_reconstruction_executed"] is False
    assert one_date.sha(source) == original_hash
    candidate = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))["manifest"]
    assert candidate["plan"]["dates"] == [one_date.DATE]
    assert candidate["plan"]["limit"] == 1
    assert set(one_date.REQUIRED_EXECUTION_SOURCES) <= set(candidate["plan"]["source_pins"])
    assert case.g.snapshot()["leases"] == {}
    assert {name: one_date.sha(path) for name, path in {
        "parent": ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
        "admission": ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
        "stop": ROOT / "artifacts/storage_governance/3638523009/stop_2b50fecb_1457c367.json",
    }.items()} == {name: case.protected_live_hashes[name] for name in ("parent", "admission", "stop")}


def test_original_production_acceptance_guard_still_rejects_fixture_results():
    lifecycle = object.__new__(production_lifecycle.ProductionRecoveryLifecycle)
    lifecycle.fixture = True
    lifecycle.selection = {"fixture_only": True}
    with pytest.raises(StorageBlocked, match="REAL_SINGLE_PASS_RESULTS_REQUIRED"):
        lifecycle.accept_production_date(None, None, reader_validator=lambda *_: None)


