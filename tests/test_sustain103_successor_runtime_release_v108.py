from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
sys.dont_write_bytecode = True

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_admin_registry_successor_v104 as v104
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as live_batch
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception
from signalforge.runtime.storage_governance_v100 import GIB, digest, sha
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance

RELEASE_DIR = ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final"
RELEASE_ZIP = RELEASE_DIR / "sustain103_june27_successor_runtime_release_v108.zip"
PREFIX_PROOF = ROOT / "artifacts/current_run/sustain103_june27_exceptional_attempt_integration_candidate_v100/accepted_prefix_physical_proof_v100.json"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


class SuccessorRuntimeReleaseV108Tests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.gettempdir()) / ("sf108-" + uuid.uuid4().hex[:10])
        self.work.mkdir(parents=True, exist_ok=False)
        self.repo = ROOT
        self.source_root = self.work / "snapshot"
        self.case_root = ROOT / "artifacts/srjpf" / ("release108-" + uuid.uuid4().hex[:10])
        self.case_root.mkdir(parents=True, exist_ok=False)
        self._extract_release()
        self._copy_registry_history()
        self._copy_release_evidence()

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)
        shutil.rmtree(self.case_root, ignore_errors=True)

    def _extract_release(self):
        self.assertTrue(RELEASE_ZIP.is_file(), "frozen V108 release ZIP is required")
        with zipfile.ZipFile(RELEASE_ZIP) as archive:
            for info in archive.infolist():
                if info.filename.startswith("snapshot/"):
                    relative = Path(info.filename[len("snapshot/"):])
                    target = self.source_root / relative
                else:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(info.filename))

    def _copy_registry_history(self):
        source = ROOT / "workflow/governance/decision_registry_v100"
        self.prefix_bytes = {}
        for _, _, path in v102._event_files(source)[:48]:
            raw = path.read_bytes(); self.prefix_bytes[path.name] = raw
        self.assertEqual(len(self.prefix_bytes), 48)

    def _copy_release_evidence(self):
        base = RELEASE_DIR
        source_map = {
            "release_zip": ("sustain103_june27_successor_runtime_release_v108.zip", "sustain103_june27_successor_runtime_release_v108.zip"),
            "release_manifest": ("release_manifest_v108.json", "release_manifest_v108.json"),
            "package_manifest": ("package_manifest_v108.json", "package_manifest_v108.json"),
            "source_inventory": ("source_inventory_v108.json", "source_inventory_v108.json"),
            "comparison_inventory": ("predecessor_comparison_inventory_v108.json", "predecessor_comparison_inventory_v108.json"),
            "validation_report": ("test_validation_report.json", "test_validation_report.json"),
            "accepted_prefix_proof": ("accepted_prefix_physical_proof_v100.json", "accepted_prefix_physical_proof_v100.json"),
            "release_guide": ("../../../docs/recovery/sustain103_june27_successor_runtime_release_v108_final.md", "sustain103_june27_successor_runtime_release_v108_final.md"),
        }
        self.refs = {}
        for key, (filename, _) in source_map.items():
            path = (base / filename).resolve()
            if key == "validation_report":
                path = self.case_root / "fixture_validation_report.json"
                report = {"format": "SUSTAIN103_SUCCESSOR_RELEASE_VALIDATION_V108",
                          "release_manifest_sha256": sha(base / "release_manifest_v108.json"),
                          "release_package_sha256": sha(base / "sustain103_june27_successor_runtime_release_v108.zip"),
                          "result": "PASS_ISOLATED_SUCCESSOR_RELEASE", "expected_tests": 9,
                          "passed": 9, "failed": 0, "fixture_only": True}
                path.write_bytes(canonical(report) + b"\n")
            self.refs[key] = {"path": path.relative_to(ROOT).as_posix(), "sha256": sha(path)}

    def _decision(self, *, decision_id=None, scope_updates=None):
        manifest = json.loads((self.repo / self.refs["release_manifest"]["path"]).read_text(encoding="utf-8"))
        scope = {
            "operation": "QUALIFY_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE",
            "scope_class": "ADMINISTRATIVE_ONLY", "gate_id": v104.GATE, "parent_gate_id": v104.PARENT_GATE,
            "next_admin_gate": v104.NEXT_GATE, "registry_sequence": 48, "registry_head_sha256": v104.BASE_HEAD,
            "batch_id": v104.BATCH_ID, "dates": [v104.DATE], "max_dates": 1,
            "exception_attempt_id": v104.EXCEPTION_ATTEMPT_ID,
            "original_failed_attempt_id": v104.ORIGINAL_ATTEMPT_ID,
            "effective_historical_source_map_sha256": v104.SOURCE_MAP_SHA256,
            "predecessor_controller_sha256": "5dbd2487bf7a38b3f3ed1a05e93fa6999cdea233690e82d92ceb1c9ecfce0067",
            "release_package_sha256": self.refs["release_zip"]["sha256"],
            "release_manifest_sha256": self.refs["release_manifest"]["sha256"],
            "package_manifest_sha256": self.refs["package_manifest"]["sha256"],
            "source_inventory_sha256": self.refs["source_inventory"]["sha256"],
            "comparison_inventory_sha256": self.refs["comparison_inventory"]["sha256"],
            "validation_report_sha256": self.refs["validation_report"]["sha256"],
            "release_guide_sha256": self.refs["release_guide"]["sha256"],
            "evidence_sha256": self.refs,
            "production_authority_granted": False, "live_production_authorized": False,
            "permit_issuance_authorized": False, "lease_activation_authorized": False,
            "reconstruction_authorized": False,
        }
        scope.update(scope_updates or {})
        record = {"record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
                  "decision_id": decision_id or ("SG-OWNER-SOURCEQUAL-SUSTAIN103-JUNE27-RELEASE-20261028T120000Z-" + uuid.uuid4().hex[:12].upper()),
                  "decision_type": "SOURCE_QUALIFICATION", "decision": "APPROVE",
                  "decided_at_utc": "2026-10-28T12:00:00Z",
                  "owner": {"authority": "Isolated owner-decision fixture only", "full_identity": "Tony Greener",
                            "stable_owner_identifier": "Tony Greener",
                            "role": "SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER under adopted charter SHA-256 " + v104.CHARTER},
                  "scope": scope, "record_sha256": None}
        record["record_sha256"] = digest(record)
        path = self.case_root / "fixture_source_qualification_decision.json"
        path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(canonical(record) + b"\n")
        return path

    def _copy_prefix_to_isolated_registry(self, name="registry"):
        source = ROOT / "workflow/governance/decision_registry_v100"
        target = self.case_root / name
        target.mkdir(parents=True, exist_ok=False)
        for filename, raw in self.prefix_bytes.items(): (target / filename).write_bytes(raw)
        return target

    def test_release_archive_manifest_and_109_comparison_contract(self):
        result = v104.verify_registry(self.repo / "workflow/governance/decision_registry_v100", repo=self.repo,
                                      source_root=self.source_root)
        self.assertEqual(result["event_count"], 48)
        manifest = json.loads((self.repo / self.refs["release_manifest"]["path"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["scope"]["dates"], ["2023-06-27"])
        self.assertEqual(manifest["scope"]["stop_before"], "2023-06-28")
        self.assertEqual(manifest["accepted_prefix"]["accepted_date_count"], 443)
        self.assertFalse(manifest["accepted_prefix"]["successor_owns_outputs"])
        inventory = json.loads((self.repo / self.refs["comparison_inventory"]["path"]).read_text(encoding="utf-8"))
        self.assertEqual((inventory["count"], inventory["counts"],
                          inventory["effective_source_map_sha256"], inventory["production_authority_granted"]),
                         (109, {"HISTORICAL_PIN_MATCH": 107, "QUALIFIED_SUCCESSOR_PIN": 2},
                          v104.SOURCE_MAP_SHA256, False))

    def test_append_cli_extends_exact_48_prefix_and_is_idempotent(self):
        registry = self._copy_prefix_to_isolated_registry("append-registry")
        decision = self._decision()
        code = "import sys; sys.path[:0]=[sys.argv[4],sys.argv[4]+'/src']; from tools.workflow.governance import signalforge_admin_registry_successor_v104 as m; sys.argv=['registry','qualify-successor-release','--repo',sys.argv[1],'--source-root',sys.argv[4],'--registry',sys.argv[2],'--decision',sys.argv[3]]; raise SystemExit(m.main())"
        for expected_status in ("APPENDED", "ALREADY_APPENDED"):
            completed = subprocess.run([sys.executable, "-B", "-c", code, str(self.repo), str(registry), str(decision), str(self.source_root)],
                                       cwd=self.repo, capture_output=True, text=True, timeout=90)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            result = json.loads(completed.stdout.strip().splitlines()[-1])
            self.assertEqual(result["status"], expected_status)
            self.assertEqual((result["event_count"], result["pending_write_count"]), (54, 0))
        after = v104.verify_registry(registry, repo=self.repo, source_root=self.source_root)
        self.assertTrue(after["release_accepted"])
        self.assertEqual(after["event_count"], 54)
        for filename, raw in self.prefix_bytes.items(): self.assertEqual((registry / filename).read_bytes(), raw)

    def test_interrupted_append_recovers_exact_pending_event(self):
        registry = self._copy_prefix_to_isolated_registry("interrupted-registry")
        decision = self._decision()
        def interrupt(stage):
            if stage == "after_pending_fsync_49": raise RuntimeError("fixture interruption")
        with self.assertRaisesRegex(RuntimeError, "fixture interruption"):
            v104.qualify_successor_release(registry, decision, repo=self.repo, source_root=self.source_root, inject=interrupt)
        self.assertEqual(len(list(registry.glob(".pending-*.json"))), 1)
        result = v104.qualify_successor_release(registry, decision, repo=self.repo, source_root=self.source_root)
        self.assertEqual((result["event_count"], result["pending_write_count"]), (54, 0))
        self.assertFalse(list(registry.glob(".pending-*.json")))

    def test_wrong_scope_and_modified_source_fail_closed(self):
        registry = self._copy_prefix_to_isolated_registry("negative-registry")
        wrong = self._decision(scope_updates={"dates": ["2023-06-27", "2023-06-28"]})
        with self.assertRaisesRegex(RuntimeError, "OWNER_DECISION_SCOPE_INVALID"):
            v104.qualify_successor_release(registry, wrong, repo=self.repo, source_root=self.source_root)
        wrong_limit = self._decision(scope_updates={"max_dates": 2})
        with self.assertRaisesRegex(RuntimeError, "OWNER_DECISION_SCOPE_INVALID"):
            v104.qualify_successor_release(registry, wrong_limit, repo=self.repo, source_root=self.source_root)
        wrong_lineage = self._decision(scope_updates={"exception_attempt_id": "b6d0a70da88a4888903ee5d6734b9158"})
        with self.assertRaisesRegex(RuntimeError, "OWNER_DECISION_SCOPE_INVALID"):
            v104.qualify_successor_release(registry, wrong_lineage, repo=self.repo, source_root=self.source_root)
        stale_head = self._decision(scope_updates={"registry_head_sha256": "0" * 64})
        with self.assertRaisesRegex(RuntimeError, "OWNER_DECISION_SCOPE_INVALID"):
            v104.qualify_successor_release(registry, stale_head, repo=self.repo, source_root=self.source_root)
        wrong_release_digest = self._decision(scope_updates={"release_package_sha256": "0" * 64})
        with self.assertRaisesRegex(RuntimeError, "OWNER_DECISION_RELEASE_DIGEST_BINDING_INVALID"):
            v104.qualify_successor_release(registry, wrong_release_digest, repo=self.repo, source_root=self.source_root)
        manifest = json.loads((self.repo / self.refs["release_manifest"]["path"]).read_text(encoding="utf-8"))
        source = self.source_root / next(iter(manifest["runtime_sources"]))
        old = source.read_bytes(); source.write_bytes(old + b"\n")
        try:
            with self.assertRaisesRegex(RuntimeError, "RELEASE_SOURCE_HASH_MISMATCH"):
                v104.qualify_successor_release(registry, self._decision(), repo=self.repo, source_root=self.source_root)
        finally:
            source.write_bytes(old)
        self.assertEqual(len(v102._event_files(registry)), 48)

    def test_expired_exception_permit_is_rejected_by_existing_governed_validator(self):
        expected_sources = {"fixture/source.py": "a" * 64}
        permit = {"scope": "BOUNDED_BATCH", "dates": list(exception.REMAINING_BATCH_DATES),
                  "max_attempts": 1, "retry_dates": [], "expires_epoch": 0,
                  "parent_plan_sha256": exception.PARENT_PLAN_SHA256,
                  "source_sha256": expected_sources,
                  "exception_decision_type": exception.decision_api.DECISION_TYPE}
        with self.assertRaisesRegex(RuntimeError, "EXCEPTION_PERMIT_EXPIRED"):
            exception.verify_candidate_permit(permit, now_epoch=1,
                                               expected_sources=expected_sources)

    def test_insufficient_capacity_blocks_preflight_before_lease_or_worker(self):
        state = self._make_retirement_state()
        governance = DispositionVolumeGovernance(state, fixture_mode=True,
                                                  free_provider=lambda: 80 * GIB)
        reference = {"qualified_predecessor_source_transitions": True}
        rows = [{"decision_date": "2023-06-27", "binding": {"fixture": "selection-only"}}]
        with patch.object(live_batch, "verify_predecessor", return_value=(reference, {})), \
             patch.object(live_batch, "frozen_rows", return_value=rows), \
             patch.object(live_batch, "verified_accepted_dates", return_value={}), \
             patch.object(live_batch, "release_qualification", return_value=None):
            result = live_batch.preflight("sustain103-june27-canary", 1, governance)
        self.assertEqual(result["phase"], "PREFLIGHT_BLOCKED")
        self.assertEqual(result["selected_dates"], ["2023-06-27"])
        self.assertFalse(result["capacity"]["capacity_passed"])
        self.assertIn({"classification": "STORAGE_ADMISSION_DENIED"}, result["blockers"])
        self.assertIsNone(result["lease"])
        self.assertFalse(result["recovery_executed"])

    def test_registry_event_corruption_rejected_without_prefix_rewrite(self):
        registry = self._copy_prefix_to_isolated_registry("corrupt-registry")
        event = sorted(registry.glob("00000048_*.json"))[0]
        event.write_bytes(event.read_bytes() + b" ")
        with self.assertRaises(RuntimeError): v104.verify_registry(registry, repo=self.repo)

    def _legacy_canary_fixture(self, *, remove_second_output=False, corrupt_determinism=False):
        fixture_root = self.case_root / "legacy-canary-reader-fixture"
        qualification = fixture_root / "qualification"
        date = "2021-08-03"
        names = {"accepted.jsonl", "valuation_stage08_12.jsonl", "pareto_dispositions.jsonl"}
        hashes = {}
        for replay in (1, 2):
            folder = qualification / f"replay_{replay}" / date
            folder.mkdir(parents=True, exist_ok=True)
            for name in sorted(names):
                path = folder / name
                path.write_bytes((f"accepted:{name}\n").encode("ascii"))
                hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        stage12 = hashes["valuation_stage08_12.jsonl"]
        stage13 = hashes["pareto_dispositions.jsonl"]
        results = [{"decision_date": date, "replay": replay,
                    "classification": "EXACT_HISTORICAL_PARITY", "candidate_identity_parity": True,
                    "stage02_authority_verified": True, "stage12_execution_success": True,
                    "stage12_exact_parity": True, "stage13_execution_success": True,
                    "stage13_exact_parity": True, "expected_stage12_sha256": stage12,
                    "expected_stage13_sha256": stage13,
                    "historical_manifest_record": {"expected_stage12_sha256": stage12,
                                                    "expected_stage13_sha256": stage13}}
                   for replay in (1, 2)]
        replay_hashes = dict(hashes)
        if corrupt_determinism:
            replay_hashes["accepted.jsonl"] = "0" * 64
        checks = [{"decision_date": date, "deterministic": True,
                   "payload_file_sha256_replay1": replay_hashes,
                   "payload_file_sha256_replay2": replay_hashes}]
        result_path = qualification / "per_date_results_v102.json"
        check_path = qualification / "deterministic_replay_checks_v102.json"
        result_path.write_bytes(canonical(results))
        check_path.write_bytes(canonical(checks))
        package = {"evidence_files": {
            result_path.relative_to(fixture_root).as_posix(): sha(result_path),
            check_path.relative_to(fixture_root).as_posix(): sha(check_path)}}
        package["package_sha256"] = digest(package)
        (qualification / "package_manifest_v102.json").write_bytes(canonical(package))
        if remove_second_output:
            (qualification / "replay_1" / date / "accepted.jsonl").unlink()
        return fixture_root, qualification, {"decision_date": date,
            "historical_manifest_record": {"expected_stage12_sha256": stage12,
                                            "expected_stage13_sha256": stage13}}

    def _run_legacy_canary_reader(self, *, remove_second_output=False, corrupt_determinism=False):
        fixture_root, qualification, row = self._legacy_canary_fixture(
            remove_second_output=remove_second_output, corrupt_determinism=corrupt_determinism)
        old = (live_batch.ROOT, live_batch.QUALIFICATION, live_batch.QUALIFICATION_SHA,
               live_batch.base.FULL_CHAIN)
        try:
            live_batch.ROOT = fixture_root
            live_batch.QUALIFICATION = qualification
            live_batch.QUALIFICATION_SHA = json.loads(
                (qualification / "package_manifest_v102.json").read_text(encoding="utf-8"))["package_sha256"]
            live_batch.base.FULL_CHAIN = {"accepted.jsonl"}
            return live_batch.verified_accepted_dates([row], type("EmptyGovernance", (), {
                "snapshot": lambda self: {"leases": {}}})())
        finally:
            (live_batch.ROOT, live_batch.QUALIFICATION, live_batch.QUALIFICATION_SHA,
             live_batch.base.FULL_CHAIN) = old

    def test_legacy_two_pass_canary_is_reused_only_from_matching_physical_hashes(self):
        result = self._run_legacy_canary_reader()
        self.assertEqual(result["2021-08-03"]["kind"], "ACCEPTED_TWO_PASS_CANARY")

    def test_corrupt_legacy_determinism_evidence_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "ACCEPTED_CANARY_ORACLE_CONFLICT|ACCEPTED_DATE_PAYLOAD_CHANGED"):
            self._run_legacy_canary_reader(corrupt_determinism=True)

    def test_missing_legacy_canary_output_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "ACCEPTED_CANARY_OUTPUT_MISSING"):
            self._run_legacy_canary_reader(remove_second_output=True)

    def _make_retirement_state(self):
        state_root = self.work / "storage-fixture"
        gov = DispositionVolumeGovernance(state_root, fixture_mode=True, free_provider=lambda: 200 * GIB)
        dead = {"pid": 2147483647, "start": 1}
        failed_id = uuid.uuid4().hex
        failed = {"status": "FAILED_BLOCKED", "run_id": "release-fixture-retired", "active_date": None,
                  "owner": dead, "workers": [], "permit": {"dates": ["2023-06-27"], "max_attempts": 1, "retry_dates": []},
                  "dates": {"2023-06-27": {"state": "FAILED_BLOCKED", "attempts": 1}}, "accounting": {},
                  "publication": None, "peak_cap": 12 * GIB, "allocated_bytes": GIB,
                  "stop_remaining": 64 * 1024**2, "retained_bytes": 0, "artifacts": {},
                  "owned_root": str(self.work / "failed-output")}
        closed_id = uuid.uuid4().hex
        closed = {"status": "CLOSED", "run_id": "release-fixture-closed", "active_date": None,
                  "owner": dead, "workers": [], "permit": {"dates": ["2000-01-01"]},
                  "dates": {"2000-01-01": {"state": "COMPLETE_ACCEPTED", "attempts": 1}},
                  "accounting": {"2000-01-01": {"receipt_sha256": "a" * 64}},
                  "publication": {"state": "PUBLISHED"}, "peak_cap": 10 * GIB,
                  "allocated_bytes": 2 * GIB, "stop_remaining": 32 * 1024**2,
                  "retained_bytes": 2 * GIB, "artifacts": {}}
        import copy
        with gov.transaction() as state:
            state["leases"][failed_id] = copy.deepcopy(failed)
            state["leases"][closed_id] = copy.deepcopy(closed)
        plan = {"lease_id": failed_id, "original_lease_sha256": digest(failed),
                "released_logical_bytes": max(0, failed["peak_cap"] - failed["allocated_bytes"]) + failed["stop_remaining"],
                "volume_id": gov.volume_id,
                "policy_sha256": gov.policy.sha256,
                "implementation_sha256": sha(ROOT / "src/signalforge/runtime/storage_governance_failed_lease_disposition_v100.py"),
                "replacement_coverage": {"2023-06-27": {"accepted": True, "identity_match": True,
                    "raw_hash_reader_verification": True}}, "forensic_evidence_verified": True,
                "no_active_recovery_reference": True, "allocation_intents_settled": True}
        gov.retire_failed(failed_id, plan, plan_sha256=digest(plan), authorize=True,
                          verify_eligibility=lambda _lease: copy.deepcopy(plan))
        return state_root

    def test_windows_preflight_cli_uses_release_resolver_and_stops_after_june27(self):
        registry = self._copy_prefix_to_isolated_registry("preflight-registry")
        decision = self._decision()
        # Isolated fixture authorization only; registry root is outside the
        # production checkout and never touches its 48 accepted records.
        v104.qualify_successor_release(registry, decision, repo=self.repo, source_root=self.source_root)
        state = self._make_retirement_state()
        proof_path = RELEASE_DIR / "accepted_prefix_physical_proof_v100.json"
        self.assertEqual(sha(proof_path), sha(PREFIX_PROOF))
        prefix = json.loads(proof_path.read_text(encoding="utf-8"))
        prefix_dates = {row["date"] for row in prefix["entries"]}
        self.assertEqual((len(prefix_dates), max(prefix_dates)), (443, "2023-06-26"))
        accepted_json = json.dumps({
            "prefix_references": {date: {"kind": "INHERITED_ACCEPTED_REFERENCE_ONLY"}
                                  for date in sorted(prefix_dates)},
            # This is a selector fixture for other earlier dates already
            # represented by existing lease accounting in production. It is
            # not accepted-prefix evidence and never enters the release.
            "fixture_accounted_dates": sorted(date for date in
                {row["decision_date"] for row in live_batch.frozen_rows()}
                if date < "2023-06-27" and date not in prefix_dates),
        }, sort_keys=True)
        accepted_path = self.case_root / "accepted_prefix_references.json"
        accepted_path.write_text(accepted_json, encoding="utf-8")
        harness = r'''import json,sys,traceback
from pathlib import Path
root=Path.cwd(); sys.path[:0]=[str(root),str(root/'src')]
from unittest.mock import patch
from signalforge.runtime.storage_governance_v100 import GIB
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as b
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v108 as release
fixture_registry=Path(sys.argv[1]); state=Path(sys.argv[2]); out=Path(sys.argv[3]); live=Path(sys.argv[4])
accepted_data=json.loads(Path(sys.argv[5]).read_text(encoding='utf-8'))
accepted=accepted_data['prefix_references']; fixture_accounted=accepted_data['fixture_accounted_dates']
assert len(accepted)==443 and max(accepted)=='2023-06-26'
original=release.effective_source_map
def accepted_map(*,registry_root=None,repo=None,source_root=None):
 try: return original(registry_root=fixture_registry,repo=live,source_root=root)
 except Exception: traceback.print_exc(); raise
gov=DispositionVolumeGovernance(state,fixture_mode=True,free_provider=lambda:200*GIB)
b.ROOT=live
b.PREDECESSOR=live/'artifacts/current_run/535_repair_per_date_scratch_release_v100'
b.base.DESIGN=live/'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
b.OUT=out
b.QUALIFICATION=live/'artifacts/current_run/519_stage02_to_stage13_recovery_canary_v102_after_both_repairs'
b.RESOLVER=live/'tools/workflow/historical_replay/production_configuration_qualification_v100.py'
b.RELEASE_RESOLVER=live/'tools/workflow/historical_replay/sustain103_successor_runtime_release_resolver_v108.py'
b.RECEIPT_ADAPTER=live/'tools/workflow/historical_replay/production_immutable_reference_receipt_v100.py'
release.base_resolver.v100_source.ROOT=live
source=release.base_resolver.v100_source; prior_root=root
def rebase(module,names):
 for name in names:
  value=getattr(module,name,None)
  if isinstance(value,Path):
   try: setattr(module,name,live/value.relative_to(prior_root))
   except ValueError: pass
rebase(source,('GATE536_PACKAGE','GATE536_ZIP','GATE536_QUALIFICATION','GATE536_OWNER_DECISION',
 'GATE536_EVENT_PATH','GATE547_AMENDMENT','GATE547_PACKAGE','GATE547_VERIFICATION',
 'SUCCESSOR_CANDIDATE_ZIP'))
rebase(source.gate547,('OUT','CORE'))
rebase(source.original.old,('ROOT','QUALIFICATION'))
rebase(source.original.base,('ROOT','DESIGN'))
source.original.base.DESIGN=live/'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
release.base_resolver.ROOT=live
def emit(manifest,failure=None):
    plan=manifest.get('plan',{}); permit=plan.get('permit',{})
    inventory=permit.get('batch_inventory',{}); transition=inventory.get('successor_source_transition',{})
    release_manifest=json.loads((live/'artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/release_manifest_v108.json').read_text(encoding='utf-8'))
    print(json.dumps({'phase':manifest.get('phase'),'selected_dates':manifest.get('selected_dates'),
      'lease':manifest.get('lease'),'recovery_executed':manifest.get('recovery_executed'),
      'blockers':manifest.get('blockers'),
      'plan_dates':plan.get('dates'),'plan_limit':plan.get('limit'),
      'permit_dates':permit.get('dates'),'permit_max_attempts':permit.get('max_attempts'),
      'permit_retry_dates':permit.get('retry_dates'),'release_hard_stop_before':release_manifest.get('scope',{}).get('stop_before'),
      'controller_transition_scope':{'date_scope':transition.get('date_scope'),
        'batch_id':transition.get('batch_id'),'max_dates':transition.get('max_dates'),
        'production_authority_granted':transition.get('production_authority_granted')},
      'capacity':manifest.get('capacity'),'plan_sha256':manifest.get('plan_sha256'),
      'qualified_predecessor_source_transitions':manifest.get('plan',{}).get('permit',{}).get('batch_inventory',{}).get('qualified_predecessor_source_transitions'),
      'failure':failure},sort_keys=True))
    return 0 if failure is None else 1
actual_verified=b.verified_accepted_dates
def _verified(rows,g):
 result=actual_verified(rows,g)
 assert {'2021-08-03','2021-08-13'} <= set(result)
 result.update(accepted)
 result.update({date:{'kind':'ISOLATED_ACCOUNTING_SELECTOR_FIXTURE'} for date in fixture_accounted})
 assert set(accepted) <= set(result)
 assert b.choose_dates(rows,result,1)==['2023-06-27']
 return result
with patch.object(b,'state_governance',return_value=gov), \
     patch.object(release,'effective_source_map',side_effect=accepted_map), \
     patch.object(b,'verified_accepted_dates',side_effect=lambda rows,g: _verified(rows,g)), \
     patch.object(b,'terminal',side_effect=emit):
 sys.argv=['capacity_capped_production_recovery_batch_v100.py','--preflight','--batch-id',
           'sustain103-june27-canary','--max-dates','1']
 raise SystemExit(b.main())
'''
        run_root = self.source_root
        out = run_root / "artifacts/srjpf/preflight-output"
        completed = subprocess.run([sys.executable, "-B", "-c", harness, str(registry), str(state), str(out),
                                    str(ROOT), str(accepted_path)],
                                   cwd=run_root, capture_output=True, text=True, timeout=180)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        result = json.loads(completed.stdout.strip().splitlines()[-1])
        self.assertEqual(result["phase"], "PREFLIGHT_READY", result)
        self.assertEqual(result["selected_dates"], ["2023-06-27"])
        self.assertEqual(result["plan_dates"], ["2023-06-27"])
        self.assertEqual(result["plan_limit"], 1)
        self.assertEqual(result["permit_dates"], ["2023-06-27"])
        self.assertEqual(result["permit_max_attempts"], 1)
        self.assertEqual(result["permit_retry_dates"], [])
        self.assertEqual(result["release_hard_stop_before"], "2023-06-28")
        self.assertEqual(result["controller_transition_scope"], {
            "date_scope": ["2023-06-27"], "batch_id": "sustain103-june27-canary",
            "max_dates": 1, "production_authority_granted": False})
        self.assertIsNone(result["lease"])
        self.assertFalse(result["recovery_executed"])
        self.assertTrue(result["capacity"]["capacity_passed"])
        self.assertEqual(result["capacity"]["hard_floor_bytes"], 70 * GIB)
        self.assertTrue(result["qualified_predecessor_source_transitions"])


if __name__ == "__main__":
    unittest.main()
