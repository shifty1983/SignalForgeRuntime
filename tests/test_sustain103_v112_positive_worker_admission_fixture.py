from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
import uuid

from tools.workflow.governance import signalforge_admin_registry_successor_v107 as registry
from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as reconciliation
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as v111

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_REGISTRY = ROOT / "workflow/governance/decision_registry_v100"
PREPARED = ROOT / "artifacts/srjpf/j27_v111_pf_20261030/batch_manifest_june27_successor_v110.json"
PREFIX = ROOT / "artifacts/srjpf/j27_v111_pf_20261030/accepted_prefix_reference_v110.json"
ENTRY_SOURCE = ROOT / "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v112.py"
DATE = "2023-06-27"
TOKEN = "SIGNALFORGE_V112_FIXTURE_ONLY_20261030"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(v111.canonical(value) + b"\n")


def _sitecustomize_source() -> str:
    # This bootstrap is generated only inside an isolated fixture. It refuses to
    # start either v112 process unless every path and the explicit fixture marker
    # match that fixture. It changes only process-local storage construction and
    # the terminal reconstruction call boundary; it does not replace validators.
    return r'''import json, os, sys
from pathlib import Path

def _stop(code):
    os._exit(code)

try:
    if os.environ.get("SF_V112_FIXTURE_MARKER") != "SIGNALFORGE_V112_FIXTURE_ONLY_20261030":
        _stop(86)
    repo = Path(os.environ["SF_V112_REPO"]).resolve()
    fixture = Path(os.environ["SF_V112_FIXTURE_ROOT"]).resolve()
    state_root = Path(os.environ["SF_V112_STATE_ROOT"]).resolve()
    if repo != Path(__ROOT__).resolve(): _stop(87)
    if fixture.parent != (repo / "artifacts" / "srjpf").resolve(): _stop(88)
    if state_root != (fixture / "state").resolve(): _stop(89)
    marker = fixture / "fixture_only.json"
    if not marker.is_file(): _stop(90)
    marker_record = json.loads(marker.read_text(encoding="utf-8"))
    if marker_record != {"fixture_only": True, "production_authority": False, "format": "V112_TEST_FIXTURE_ONLY_V1"}:
        _stop(91)
    if state_root == (repo / "artifacts" / "storage_governance").resolve() or not state_root.is_relative_to(fixture):
        _stop(92)
    sys.path[:0] = [str(repo), str(repo / "src")]
    import zstandard
    from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
    from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance as OriginalGovernance
    from signalforge.runtime.storage_governance_v100 import process_identity
    from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as reconciliation
    from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as release_resolver
    release_resolver.verify_registry = lambda path, repo, source_root=None: reconciliation.legacy_registry(
        path, repo=repo)

    streamlined = None
    recovery_registry = os.environ.get("SF_STREAMLINED_RECOVERY_REGISTRY")
    recovery_fixture = os.environ.get("SF_STREAMLINED_RECOVERY_FIXTURE")
    if recovery_registry or recovery_fixture:
        if not recovery_registry or not recovery_fixture: _stop(94)
        from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as recovery_admin
        from tools.workflow.historical_replay import sustain103_recovery_runtime_candidate_v100 as recovery_runtime
        streamlined = recovery_admin.bind_fixture_runtime_context(Path(recovery_registry),
            fixture=Path(recovery_fixture), runtime_module=recovery_runtime)
        original_qualification = release_resolver.qualification
        def _qualified(date):
            accepted = original_qualification(date)
            streamlined.qualification(date)
            return accepted
        release_resolver.qualification = _qualified

    log_path = fixture / "subprocess_bootstrap.jsonl"
    def _log(kind, extra=None):
        row = {"kind": kind, "pid": os.getpid(), "python": sys.executable,
               "zstandard": zstandard.__version__, "identity": process_identity(),
               "fixture_root": str(fixture), "state_root": str(state_root),
               "fixture_mode": True}
        if streamlined is not None:
            row["streamlined_registry_head"] = streamlined.verified["head_sha256"]
            row["streamlined_source_qualified"] = streamlined.verified["forward_source_qualified"]
        if extra: row.update(extra)
        with log_path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
            stream.flush(); os.fsync(stream.fileno())

    def _governance(state=None, *args, **kwargs):
        requested = state_root if state is None else Path(state).resolve()
        if requested != state_root or not requested.is_relative_to(fixture):
            raise RuntimeError("FIXTURE_STORAGE_ROOT_MISMATCH")
        if kwargs.get("fixture_mode", True) is not True:
            raise RuntimeError("FIXTURE_MODE_REQUIRED")
        kwargs["fixture_mode"] = True
        obj = OriginalGovernance(requested, *args, **kwargs)
        if obj.fixture_mode is not True or obj.root.resolve() != state_root:
            raise RuntimeError("FIXTURE_GOVERNANCE_IDENTITY_MISMATCH")
        _log("GOVERNANCE_CONSTRUCTED")
        return obj

    batch.DispositionVolumeGovernance = _governance
    batch.state_governance = lambda: _governance(state_root)

    original_lifecycle = batch.DateOwnedScratchRecoveryLifecycle

    def _fixture_lifecycle(*args, **kwargs):
        governance = args[0] if args else kwargs.get("governance")
        if governance is None or governance.fixture_mode is not True:
            raise RuntimeError("FIXTURE_LIFECYCLE_REQUIRES_FIXTURE_GOVERNANCE")
        if kwargs.get("fixture_mode", True) is not True:
            raise RuntimeError("FIXTURE_LIFECYCLE_MODE_MISMATCH")
        kwargs["fixture_mode"] = True
        return original_lifecycle(*args, **kwargs)

    def _stop_before_reconstruction(self, *args, **kwargs):
        _log("RECONSTRUCTION_BOUNDARY_REACHED", {"original_method_body_entered": False,
              "historical_reconstruction_executed": False})
        boundary = fixture / "reconstruction_stop_boundary.json"
        payload = {"fixture_only": True, "decision_date": "2023-06-27",
                   "boundary": "BEFORE_ORIGINAL_RECONSTRUCT_ONCE_BODY",
                   "original_method_body_entered": False,
                   "historical_reconstruction_executed": False,
                   "identity": process_identity()}
        with boundary.open("xb") as stream:
            stream.write(json.dumps(payload, sort_keys=True).encode("ascii") + b"\n")
            stream.flush(); os.fsync(stream.fileno())
        raise RuntimeError("TEST_ONLY_STOP_BEFORE_HISTORICAL_RECONSTRUCTION")

    original_lifecycle.reconstruct_once = _stop_before_reconstruction
    batch.DateOwnedScratchRecoveryLifecycle = _fixture_lifecycle

    def _fixture_terminal(manifest, failure=None):
        # Keep the original admission and failure semantics, but prevent the
        # shared production terminal-output trio from being rewritten by a test.
        print("FIXTURE_CONTROLLER_TERMINAL " + json.dumps({
            "phase": manifest.get("phase"), "failure": str(failure) if failure else None,
            "fixture_only": True, "shared_terminal_files_written": False}, sort_keys=True), flush=True)
        return 0 if manifest.get("phase") in ("PREFLIGHT_READY", "COMPLETE") else 1

    batch.terminal = _fixture_terminal
    _log("BOOTSTRAP_READY")
except BaseException as exc:
    try:
        fixture = Path(os.environ.get("SF_V112_FIXTURE_ROOT", ".")).resolve()
        if fixture.exists() and fixture.is_relative_to(Path(__file__).resolve().parent):
            (fixture / "bootstrap_failure.txt").write_text(type(exc).__name__ + ":" + str(exc), encoding="ascii")
    finally:
        _stop(93)
'''.replace("__ROOT__", repr(str(ROOT)))


class V112PositiveWorkerAdmissionFixtureTests(unittest.TestCase):
    def setUp(self):
        self.fixture = (ROOT / "artifacts" / "srjpf" / ("v112f_" + uuid.uuid4().hex[:8])).resolve()
        self.fixture.mkdir()
        self.addCleanup(self._cleanup_fixture)
        self.state = self.fixture / "state"
        self.registry_root = self.fixture / "registry"
        self.batch_dir = self.fixture / "batches" / "sustain103-june27-canary"
        self.batch_dir.mkdir(parents=True)
        self.manifest_path = self.batch_dir / "manifest.json"
        self.authorization_path = self.fixture / "fixture_authorization.json"
        self.prefix_path = self.fixture / "accepted_prefix_reference.json"
        self.entry_path = self.fixture / "entry.py"
        self.stop_path = self.fixture / "reconstruction_stop_boundary.json"
        self.marker_path = self.fixture / "fixture_only.json"
        self.marker_path.write_text(json.dumps({"fixture_only": True,
            "production_authority": False, "format": "V112_TEST_FIXTURE_ONLY_V1"},
            sort_keys=True), encoding="ascii")
        self.registry_source = Path(os.environ.get("SF_V112_SEQUENCE78_REGISTRY",
            str(CANONICAL_REGISTRY))).resolve()
        self.expected_registry = reconciliation.legacy_registry(self.registry_source, repo=ROOT)
        self._copy_registry()
        prefix_source = Path(os.environ.get("SF_V112_PREFIX_REFERENCE", str(PREFIX))).resolve()
        shutil.copyfile(prefix_source, self.prefix_path)
        shutil.copyfile(ENTRY_SOURCE, self.entry_path)
        (self.fixture / "sitecustomize.py").write_text(_sitecustomize_source(), encoding="ascii")
        self._create_manifest_and_authorization()
        # Check actual Windows create/read capability before any controller run.
        probe = self.fixture / "io_probe.txt"
        probe.write_bytes(b"fixture-read-write-ok")
        self.assertEqual(probe.read_bytes(), b"fixture-read-write-ok")
        probe.unlink()

    def _cleanup_fixture(self):
        if self.fixture.exists():
            shutil.rmtree(self.fixture)

    def _copy_registry(self):
        self.registry_root.mkdir()
        source_events = registry.v102._event_files(self.registry_source)
        self.assertEqual(len(source_events), self.expected_registry["event_count"])
        for _, _, source in source_events:
            shutil.copyfile(source, self.registry_root / source.name)
        verified = reconciliation.legacy_registry(self.registry_root, repo=ROOT)
        self.assertEqual(verified["event_count"], self.expected_registry["event_count"])
        self.assertEqual(verified["head_sha256"], self.expected_registry["head_sha256"])
        self.assertEqual(verified["pending_write_count"], 0)

    def _create_manifest_and_authorization(self):
        prepared_source = Path(os.environ.get("SF_V112_PREPARED_MANIFEST", str(PREPARED))).resolve()
        envelope = json.loads(prepared_source.read_text(encoding="utf-8-sig"))
        manifest = envelope["manifest"]
        self.assertEqual(envelope["sha256"], v111.digest(manifest))
        plan = manifest["plan"]
        permit = plan["permit"]
        self.assertEqual(plan["dates"], [DATE])
        self.assertEqual(plan["limit"], 1)
        self.assertEqual(permit["dates"], [DATE])
        self.assertEqual(permit["retry_dates"], [])
        self.assertEqual(permit["max_attempts"], 1)
        self.assertEqual(permit["original_attempt_history"], {
            "attempt_id": v111.ORIGINAL_ATTEMPT_ID, "attempts": 1,
            "state": "FAILED_BLOCKED", "max_attempts": 1, "retry_dates": []})

        permit["controller_path"] = str(self.entry_path.resolve())
        permit["controller_sha256"] = sha(self.entry_path)
        permit["expires_epoch"] = int(time.time()) + 7200
        permit["governance_context"] = {
            "authorization_path": str(self.authorization_path.resolve()),
            "registry_root": str(self.registry_root.resolve()),
            "prefix_reference_path": str(self.prefix_path.resolve()),
        }
        prefix_envelope = json.loads(self.prefix_path.read_text(encoding="utf-8"))
        permit["prefix_reference_sha256"] = prefix_envelope["sha256"]
        plan["owned_root"] = str((self.fixture / "owned" / "j27").resolve())
        plan["source_pins"][self.entry_path.relative_to(ROOT).as_posix()] = sha(self.entry_path)
        plan["permit_sha256"] = v111.digest(permit)
        manifest["phase"] = "PREFLIGHT_READY"
        manifest["lease"] = None
        manifest["active_date"] = None
        manifest["completed"] = {}
        manifest["failure"] = None
        manifest["recovery_executed"] = False
        manifest["plan_sha256"] = v111.digest(plan)

        authorization = {
            "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
            "decision_id": "FIXTURE-ONLY-V112-JUNE27-ADMISSION",
            "decision_type": "LIVE_PRODUCTION_CONTINUATION",
            "decision": "APPROVE",
            "decision_timestamp": "FIXTURE_ONLY_NOT_A_PRODUCTION_DECISION",
            "owner": {"full_identity": "Tony Greener",
                "stable_owner_identifier": "Tony Greener",
                "role": "System Owner under charter " + v111.CHARTER},
            "scope": {"fixture_only": True,
                "operation": "RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY",
                "scope_class": "LIVE_PRODUCTION_ONLY",
                "production_authority_granted": True,
                "dates": [DATE], "plan_sha256": manifest["plan_sha256"],
                "permit_sha256": v111.digest(permit),
                "exceptional_decision_event_sha256": permit["exceptional_decision_event_sha256"],
                "prefix_reference_sha256": permit["prefix_reference_sha256"],
                "effective_source_map_sha256": v111.EFFECTIVE_SOURCE_MAP_SHA256},
            "record_sha256": None,
        }
        authorization["record_sha256"] = v111.digest(authorization)
        _write_json(self.authorization_path, authorization)
        _write_json(self.manifest_path, {"manifest": manifest, "sha256": v111.digest(manifest)})

    def _fixture_env(self, *, marker: bool = True, state: Path | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join((str(self.fixture), str(ROOT), str(ROOT / "src")))
        env["PYTHONNOUSERSITE"] = "1"
        env["SF_V112_REPO"] = str(ROOT)
        env["SF_V112_FIXTURE_ROOT"] = str(self.fixture)
        env["SF_V112_STATE_ROOT"] = str((state or self.state).resolve())
        if marker:
            env["SF_V112_FIXTURE_MARKER"] = TOKEN
        else:
            env.pop("SF_V112_FIXTURE_MARKER", None)
        return env

    def _run(self, args: list[str], *, marker: bool = True,
             state: Path | None = None) -> subprocess.CompletedProcess[str]:
        self.assertIn(".venv", sys.executable.lower())
        return subprocess.run([sys.executable, "-B", str(self.entry_path), *args],
            cwd=ROOT, env=self._fixture_env(marker=marker, state=state),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)

    def _execute_args(self) -> list[str]:
        envelope = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        manifest = envelope["manifest"]
        return ["execute", "--repo", str(ROOT), "--batch", str(self.manifest_path),
            "--plan-sha256", manifest["plan_sha256"], "--authorization", str(self.authorization_path),
            "--registry", str(self.registry_root), "--prefix-reference", str(self.prefix_path),
            "--max-dates", "1", "--batch-id", "sustain103-june27-canary", "--live-authorized"]

    def test_real_controller_worker_registration_stops_before_reconstruction(self):
        result = self._run(self._execute_args())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("TEST_ONLY_STOP_BEFORE_HISTORICAL_RECONSTRUCTION", result.stdout)
        self.assertTrue(self.stop_path.is_file())
        stop = json.loads(self.stop_path.read_text(encoding="ascii"))
        self.assertEqual(stop["boundary"], "BEFORE_ORIGINAL_RECONSTRUCT_ONCE_BODY")
        self.assertFalse(stop["original_method_body_entered"])
        self.assertFalse(stop["historical_reconstruction_executed"])

        state_envelope = json.loads((self.state / "admission_state_v100.json").read_text(encoding="utf-8"))
        state = state_envelope["state"]
        self.assertTrue(state["fixture_mode"])
        self.assertEqual(state_envelope["sha256"], v111.digest(state))
        self.assertEqual(len(state["leases"]), 1)
        lease_id, lease = next(iter(state["leases"].items()))
        self.assertEqual(lease["status"], "FAILED_BLOCKED")
        self.assertEqual(lease["active_date"], None)
        self.assertEqual(lease["permit"]["dates"], [DATE])
        self.assertEqual(lease["permit"]["max_attempts"], 1)
        self.assertEqual(lease["permit"]["retry_dates"], [])
        attempt = lease["dates"][DATE]
        self.assertEqual(attempt["attempts"], 1)
        self.assertEqual(attempt["attempt_id"], "7762ceaa377644fd9b4ecda9a03e4f00")
        self.assertEqual(attempt["exceptional_lineage"]["parent_attempt_id"], v111.ORIGINAL_ATTEMPT_ID)
        self.assertEqual(len(lease["workers"]), 1)
        owner, worker = lease["owner"], lease["workers"][0]
        self.assertNotEqual(owner["pid"], worker["pid"])
        self.assertTrue(owner.get("start"))
        self.assertTrue(worker.get("start"))
        self.assertEqual(lease["accounting"], {})
        self.assertIsNone(lease["publication"])
        self.assertFalse(lease["dates"][DATE].get("checkpoint_generation"))
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))["manifest"]
        self.assertEqual(manifest["plan"]["dates"], [DATE])
        self.assertEqual(manifest["phase"], "FAILED_BLOCKED")
        self.assertFalse(manifest["recovery_executed"])

        boot = [json.loads(line) for line in (self.fixture / "subprocess_bootstrap.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertGreaterEqual(len([x for x in boot if x["kind"] == "GOVERNANCE_CONSTRUCTED"]), 2)
        process_rows = [x for x in boot if x["kind"] == "GOVERNANCE_CONSTRUCTED"]
        self.assertGreaterEqual(len({x["pid"] for x in process_rows}), 2)
        self.assertTrue(all(x["fixture_mode"] and x["zstandard"] and ".venv" in x["python"].lower() for x in process_rows))
        self.assertEqual(reconciliation.legacy_registry(self.registry_root, repo=ROOT)["event_count"],
                         self.expected_registry["event_count"])
        self.assertFalse((self.fixture / "accepted").exists())

        # The registered worker is now deliberately made conflicting in this
        # fixture only. The actual worker CLI must reject attach before it can
        # reach the reconstruction stop seam.
        with _fixture_governance(self.state).transaction() as current:
            current_lease = current["leases"][lease_id]
            current_lease["status"] = "RUNNING"
            current_lease["active_date"] = DATE
            current_lease["workers"] = [worker]
        manifest["phase"] = "RUNNING"
        manifest["lease"] = lease_id
        manifest["active_date"] = DATE
        _write_json(self.manifest_path, {"manifest": manifest, "sha256": v111.digest(manifest)})
        worker_result = self._run(["worker", "--repo", str(ROOT), "--batch", str(self.manifest_path),
            "--state", str(self.state), "--lease", lease_id, "--date", DATE])
        self.assertNotEqual(worker_result.returncode, 0)
        self.assertIn("SINGLE_WORKER_REQUIRED", worker_result.stdout)

        # An incorrect lease identity is rejected by the real worker comparison.
        current_manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))["manifest"]
        current_manifest["lease"] = lease_id
        current_manifest["phase"] = "RUNNING"
        current_manifest["active_date"] = DATE
        _write_json(self.manifest_path, {"manifest": current_manifest,
            "sha256": v111.digest(current_manifest)})
        wrong_lease = self._run(["worker", "--repo", str(ROOT), "--batch", str(self.manifest_path),
            "--state", str(self.state), "--lease", "0" * 32, "--date", DATE])
        self.assertNotEqual(wrong_lease.returncode, 0)
        self.assertIn("WORKER_NOT_ADMITTED_BY_BATCH", wrong_lease.stdout)

    def test_streamlined_registry_view_is_rechecked_in_controller_and_worker_processes(self):
        # Combine the candidate's append-only fixture successor with the real
        # v112 fresh-process controller/worker admission path. The v112
        # production release checks still run first; the additive candidate
        # source qualification is an additional fail-closed check.
        from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as admin
        from tools.workflow.historical_replay import sustain103_recovery_runtime_candidate_v100 as runtime

        fixture_parent = ROOT / "artifacts/current_run/.isolated"
        fixture_parent.mkdir(parents=True, exist_ok=True)
        recovery_fixture = fixture_parent / ("recon_streamlined_v112_" + uuid.uuid4().hex[:12])
        recovery_fixture.mkdir()
        recovery_registry = recovery_fixture / "registry"
        (recovery_fixture / "streamlined_fixture_marker.json").write_bytes(
            admin.canonical({**admin.FIXTURE_MARKER, "fixture_id": recovery_fixture.name}) + b"\n")
        try:
            base = ROOT / "workflow/governance/decision_registry_v100"
            admin.migrate_fixture_registry(base, recovery_registry, fixture=recovery_fixture)
            runtime_sources = {
                "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py":
                    admin.sha_file(ROOT / "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py"),
                "tools/workflow/historical_replay/sustain103_recovery_runtime_candidate_v100.py":
                    admin.sha_file(runtime.__file__),
            }
            policy_scope = {"runtime_sources": runtime_sources,
                "runtime_source_set_sha256": admin.digest(runtime_sources),
                "scope_class": "ADMINISTRATIVE_ONLY", "base_sequence": admin.BASE_SEQUENCE,
                "base_head": admin.BASE_HEAD, "base_files_sha256": admin.BASE_FILES_SHA256,
                "historical_payload_verified": False, "policy_sha256": "a" * 64,
                "permit_issuance_authorized": False, "live_production_authorized": False}
            admin.append_fixture_decision(recovery_registry, fixture=recovery_fixture,
                decision_type="POLICY_ACCEPTANCE", scope=policy_scope)
            source_scope = {**policy_scope, "release_sha256": "b" * 64,
                            "source_map_sha256": "c" * 64,
                            "validation_report_sha256": "f" * 64,
                            "technical_review_sha256": "1" * 64}
            admin.append_fixture_decision(recovery_registry, fixture=recovery_fixture,
                decision_type="SOURCE_QUALIFICATION", scope=source_scope)
            admin.append_fixture_decision(recovery_registry, fixture=recovery_fixture,
                decision_type="EVIDENCE_GAP_DISPOSITION", scope={"historical_gap": {
                    "path": admin.GAP_PATH, "expected_sha256": admin.GAP_EXPECTED_SHA256,
                    "current_sha256": admin.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"}})
            lineage_attempt_id = uuid.uuid4().hex
            admin.append_fixture_decision(recovery_registry, fixture=recovery_fixture,
                decision_type="FRESH_LINEAGE_AUTHORIZATION", scope={
                    "date": "2023-06-27", "lineage_sequence": 3,
                    "parent_attempt_ids": [admin.OLD_ATTEMPT, admin.CONSUMED_SUCCESSOR_ATTEMPT],
                    "attempt_id": lineage_attempt_id, "new_namespace_sha256": "d" * 64,
                    "max_attempts": 1, "retry_dates": []})
            admin.append_fixture_decision(recovery_registry, fixture=recovery_fixture,
                decision_type="HISTORICAL_CAMPAIGN_AUTHORIZATION", scope={
                    "scope_class": "FIXTURE_ONLY", "dates": ["2023-06-28", "2023-06-29", "2023-06-30"],
                    "max_dates": 3, "max_workers": 1, "max_attempts_per_date": 1,
                    "automatic_retry": False, "stop_on_first_failure": True,
                    "storage_floor_bytes": 70 * 1024**3, "reserve_bytes": 5 * 1024**3,
                    "release_sha256": "b" * 64, "source_map_sha256": "c" * 64,
                    "plan_sha256": "e" * 64, "exceptional_attempt_id": lineage_attempt_id})
            expected = admin.verify_fixture_registry(recovery_registry, fixture=recovery_fixture)
            env = {"SF_STREAMLINED_RECOVERY_REGISTRY": str(recovery_registry.resolve()),
                   "SF_STREAMLINED_RECOVERY_FIXTURE": str(recovery_fixture.resolve())}
            prior = {key: os.environ.get(key) for key in env}
            os.environ.update(env)
            try:
                result = self._run(self._execute_args())
            finally:
                for key, value in prior.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
            bootstrap_failure = (self.fixture / "bootstrap_failure.txt").read_text(encoding="ascii") \
                if (self.fixture / "bootstrap_failure.txt").is_file() else ""
            self.assertEqual(result.returncode, 0, result.stdout + bootstrap_failure)
            self.assertIn("TEST_ONLY_STOP_BEFORE_HISTORICAL_RECONSTRUCTION", result.stdout)
            boot = [json.loads(line) for line in (self.fixture / "subprocess_bootstrap.jsonl").read_text(
                encoding="utf-8").splitlines()]
            checked = [row for row in boot if row.get("kind") == "GOVERNANCE_CONSTRUCTED"]
            self.assertGreaterEqual(len({row["pid"] for row in checked}), 2)
            self.assertTrue(all(row.get("streamlined_source_qualified") is True and
                                row.get("streamlined_registry_head") == expected["head_sha256"]
                                for row in checked))
            self.assertFalse(json.loads(self.stop_path.read_text(encoding="ascii"))[
                "historical_reconstruction_executed"])
        finally:
            if recovery_fixture.exists():
                shutil.rmtree(recovery_fixture)

    def test_fixture_bootstrap_fails_closed_without_marker_or_with_wrong_storage_root(self):
        args = ["controller", "--validate-only", "--repo", str(ROOT), "--batch", str(self.manifest_path),
            "--plan-sha256", json.loads(self.manifest_path.read_text(encoding="utf-8"))["manifest"]["plan_sha256"],
            "--authorization", str(self.authorization_path), "--registry", str(self.registry_root),
            "--prefix-reference", str(self.prefix_path)]
        missing = self._run(args, marker=False)
        self.assertEqual(missing.returncode, 86)
        wrong_root = self.fixture / "other_state"
        wrong = self._run(args, state=wrong_root)
        self.assertEqual(wrong.returncode, 89)
        self.assertFalse(wrong_root.exists())
        self.assertFalse(self.state.exists())

    def test_worker_argument_missing_malformed_duplicate_and_out_of_scope_fail_closed(self):
        prefix = ["--worker", "--repo", str(ROOT), "--batch", str(self.manifest_path),
                  "--state", str(self.state)]
        cases = (
            ("missing_lease", ["--date", DATE], "WORKER_LEASE_ARGUMENT_REQUIRED"),
            ("missing_date", ["--lease", "a" * 32], "WORKER_DATE_ARGUMENT_REQUIRED"),
            ("malformed_lease", ["--lease", "not-a-lease", "--date", DATE], "WORKER_LEASE_ID_INVALID"),
            ("malformed_date", ["--lease", "a" * 32, "--date", "2023-2-27"], "WORKER_DATE_FORMAT_INVALID"),
            ("duplicate_lease", ["--lease", "a" * 32, "--lease", "b" * 32, "--date", DATE],
             "WORKER_LEASE_ARGUMENT_REQUIRED:EXACTLY_ONE_REQUIRED"),
            ("duplicate_date", ["--lease", "a" * 32, "--date", DATE, "--date", DATE],
             "WORKER_DATE_ARGUMENT_REQUIRED:EXACTLY_ONE_REQUIRED"),
            ("out_of_scope", ["--lease", "a" * 32, "--date", "2023-06-28"],
             "WORKER_DATE_SCOPE_MISMATCH"),
        )
        for name, fields, blocker in cases:
            with self.subTest(name=name):
                result = self._run([*prefix, *fields])
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn(blocker, result.stdout)
                self.assertFalse(self.state.exists())

    def test_tampered_manifest_and_wrong_permit_fail_before_admission(self):
        original = self.manifest_path.read_bytes()
        altered_envelope = json.loads(original.decode("utf-8"))
        altered_envelope["manifest"]["plan"]["limit"] = 2
        self.manifest_path.write_bytes(v111.canonical(altered_envelope) + b"\n")
        tampered = self._run(self._execute_args())
        self.assertNotEqual(tampered.returncode, 0)
        self.assertIn("BATCH_MANIFEST_DIGEST_INVALID", tampered.stdout)
        self.manifest_path.write_bytes(original)

        envelope = json.loads(original.decode("utf-8"))
        manifest = envelope["manifest"]
        permit = manifest["plan"]["permit"]
        permit["dates"] = ["2023-06-28"]
        manifest["plan"]["permit_sha256"] = v111.digest(permit)
        manifest["plan_sha256"] = v111.digest(manifest["plan"])
        envelope["sha256"] = v111.digest(manifest)
        _write_json(self.manifest_path, envelope)
        wrong_permit = self._run(self._execute_args())
        self.assertNotEqual(wrong_permit.returncode, 0)
        self.assertIn("HARD_JUNE27_ONLY_PLAN_OR_PERMIT_REQUIRED", wrong_permit.stdout)
        self.assertFalse(self.state.exists())

    def test_stale_registry_snapshot_fails_closed_before_controller_admission(self):
        last = sorted(self.registry_root.glob("*.json"))[-1]
        last.write_bytes(last.read_bytes() + b" ")
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))["manifest"]
        result = self._run(["controller", "--validate-only", "--repo", str(ROOT),
            "--batch", str(self.manifest_path), "--plan-sha256", manifest["plan_sha256"],
            "--authorization", str(self.authorization_path), "--registry", str(self.registry_root),
            "--prefix-reference", str(self.prefix_path)])
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("CHILD_CONTEXT_VALIDATED_NO_ADMISSION", result.stdout)
        self.assertFalse(self.state.exists())


def _fixture_governance(state_root: Path):
    from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance
    # This helper exists only in the unittest process to prepare a deliberate
    # conflicting-worker negative fixture. Production constructors are untouched.
    return DispositionVolumeGovernance(state_root, fixture_mode=True)


if __name__ == "__main__":
    unittest.main()
