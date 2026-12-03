from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
TEST_ROOT = ROOT / "artifacts/current_run/.isolated/sustain103-postv109-20261029/t"
REGISTRY = ROOT / "workflow/governance/decision_registry_v100"
PREFLIGHT = ROOT / "artifacts/current_run/537_capacity_capped_production_recovery_batch_v101/batches/sustain103-june27-canary/batch_manifest.json"
STATE = ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json"
ADAPTER = ROOT / "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v110.py"
PYTHON = ROOT / ".venv/Scripts/python.exe"


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PostV109PrepareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert PYTHON.is_file() and PREFLIGHT.is_file() and STATE.is_file()
        assert TEST_ROOT.is_dir(), "isolated test root must be created before running"

    def fixture(self):
        base = TEST_ROOT / uuid.uuid4().hex[:8]
        base.mkdir(parents=True)
        registry = base / "registry"
        batch = base / "b"
        registry.mkdir()
        batch.mkdir(parents=True)
        files = sorted(REGISTRY.glob("[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_*.json"))
        for path in files:
            shutil.copyfile(path, registry / path.name)
        shutil.copyfile(PREFLIGHT, batch / "batch_manifest.json")
        self.assertEqual(len(files), 60)
        return base, registry, batch, {p.name: p.read_bytes() for p in files}

    def cli(self, batch: Path, registry: Path, state: Path = STATE, operation: str = "prepare",
            extra: tuple[str, ...] = ()):
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        return subprocess.run(
            [str(PYTHON), "-B", str(ADAPTER), operation, "--repo", str(ROOT),
             "--batch", str(batch / "batch_manifest.json"), "--registry", str(registry),
             "--state", str(state), *extra], cwd=ROOT, env=env, capture_output=True,
            text=True, timeout=180,
        )

    def prepare_success(self):
        base, registry, batch, original_events = self.fixture()
        result = self.cli(batch, registry)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        response = json.loads(result.stdout)
        self.assertEqual(response["decision"], "JUNE27_ONE_DATE_CANDIDATE_PREPARED_NOT_AUTHORIZED")
        self.assertEqual(response["date_scope"], ["2023-06-27"])
        self.assertFalse(response["lease_created"])
        self.assertFalse(response["worker_launched"])
        self.assertFalse(response["historical_reconstruction_executed"])
        return base, registry, batch, original_events, response

    def _fixture_authorization(self, manifest_path: Path, prefix_path: Path, registry: Path):
        from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v110 as adapter
        envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = envelope["manifest"]
        permit = manifest["plan"]["permit"]
        runner = manifest_path.parent / "isolated_controller.py"
        runner.write_text(
            "from pathlib import Path\nimport sys\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from tools.workflow.historical_replay.sustain103_june27_one_date_successor_v110 import main\n"
            "sys.argv[0] = str(Path(__file__).resolve())\n"
            "raise SystemExit(main())\n", encoding="ascii")
        permit["controller_path"] = str(runner.resolve())
        permit["controller_sha256"] = sha(runner)
        manifest["plan"]["permit_sha256"] = digest(permit)
        manifest["plan_sha256"] = digest(manifest["plan"])
        envelope = {"manifest": manifest, "sha256": digest(manifest)}
        manifest_path.write_bytes(canonical(envelope) + b"\n")
        auth = {
            "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
            "decision_id": "FIXTURE-ONLY-V110-" + uuid.uuid4().hex,
            "decision_type": "LIVE_PRODUCTION_CONTINUATION", "decision": "APPROVE",
            "owner": {"full_identity": "Tony Greener", "stable_owner_identifier": "Tony Greener",
                      "role": "SignalForge Single-Owner Governance Charter " + adapter.CHARTER},
            "scope": {"fixture_only": True,
                "operation": "RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY",
                "scope_class": "LIVE_PRODUCTION_ONLY", "production_authority_granted": True,
                "dates": ["2023-06-27"], "plan_sha256": manifest["plan_sha256"],
                "permit_sha256": digest(permit),
                "exceptional_decision_event_sha256": permit["exceptional_decision_event_sha256"],
                "prefix_reference_sha256": permit["prefix_reference_sha256"],
                "effective_source_map_sha256": adapter.EFFECTIVE_SOURCE_MAP_SHA256},
            "record_sha256": None,
        }
        auth["record_sha256"] = digest(auth)
        path = Path(permit["governance_context"]["authorization_path"])
        path.write_bytes(canonical(auth) + b"\n")
        return path

    def test_real_cli_prepares_one_date_and_reuses_443_prefix_by_reference(self):
        _base, registry, batch, original_events, response = self.prepare_success()
        manifest_path = Path(response["manifest_path"])
        prefix_path = Path(response["prefix_reference_path"])
        self.assertTrue(manifest_path.is_file() and prefix_path.is_file())
        envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = envelope["manifest"]
        self.assertEqual(envelope["sha256"], digest(manifest))
        self.assertEqual(manifest["phase"], "PREFLIGHT_READY")
        self.assertEqual(manifest["plan"]["dates"], ["2023-06-27"])
        self.assertEqual(manifest["plan"]["limit"], 1)
        permit = manifest["plan"]["permit"]
        self.assertEqual(permit["dates"], ["2023-06-27"])
        self.assertEqual(permit["max_attempts"], 1)
        self.assertEqual(permit["retry_dates"], [])
        self.assertEqual(manifest["plan_sha256"], digest(manifest["plan"]))
        self.assertEqual(permit["lineage_kind"], "JUNE27_EXCEPTIONAL_SUCCESSOR_CANARY")
        self.assertEqual(permit["original_failed_attempt_id"], "b6d0a70da88a4888903ee5d6734b9158")
        self.assertEqual(permit["original_attempt_history"]["state"], "FAILED_BLOCKED")
        self.assertEqual(permit["original_attempt_history"]["attempts"], 1)
        self.assertEqual(permit["exception_attempt_id"], "7762ceaa377644fd9b4ecda9a03e4f00")
        self.assertEqual(permit["effective_source_map_sha256"], "a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4")
        self.assertEqual(permit["prefix_proof_sha256"], "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a")

        prefix_envelope = json.loads(prefix_path.read_text(encoding="utf-8"))
        prefix = prefix_envelope["prefix_reference"]
        self.assertEqual(prefix_envelope["sha256"], digest(prefix))
        self.assertEqual(prefix_envelope["sha256"], response["prefix_reference_sha256"])
        self.assertEqual(prefix["record_sha256"], digest({key: value for key, value in prefix.items()
                                                           if key != "record_sha256"}))
        self.assertEqual(prefix["accepted_date_count"], 443)
        self.assertEqual(prefix["accepted_dates"][-1], "2023-06-26")
        self.assertEqual(prefix["accounting_owner"], "ORIGINAL_ACCEPTED_LEASES")
        for key in ("successor_lease_owns_prefix", "successor_accounting_includes_prefix",
                    "successor_checkpoint_contains_prefix", "outputs_copied", "reconstruction_executed"):
            self.assertFalse(prefix[key], key)
        self.assertFalse(prefix["sealed_payloads_rehashed"])
        for name, raw in original_events.items():
            self.assertEqual((registry / name).read_bytes(), raw)

        first_manifest = manifest_path.read_bytes()
        first_prefix = prefix_path.read_bytes()
        again = self.cli(batch, registry)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(manifest_path.read_bytes(), first_manifest)
        self.assertEqual(prefix_path.read_bytes(), first_prefix)

    def test_full_admission_validator_passes_fixture_context_but_execute_stays_closed(self):
        from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v110 as adapter
        _base, registry, batch, _original_events, response = self.prepare_success()
        manifest_path = Path(response["manifest_path"])
        prefix_path = Path(response["prefix_reference_path"])
        authorization = self._fixture_authorization(manifest_path, prefix_path, registry)
        fixture_plan_sha = json.loads(manifest_path.read_text(encoding="utf-8"))["manifest"]["plan_sha256"]
        checked = adapter.validate_one_date_manifest(manifest_path=manifest_path,
            plan_sha256=fixture_plan_sha, authorization_path=authorization,
            registry_root=registry, prefix_reference_path=prefix_path, repo=ROOT)
        self.assertEqual(checked["date_scope"], ["2023-06-27"])
        self.assertEqual(checked["accepted_prefix_count"], 443)
        self.assertFalse(checked["fixture_results_authorized_as_historical"])
        with self.assertRaisesRegex(adapter.OneDateBlocked,
                                    "EXPLICIT_LIVE_CONTINUATION_FLAG_REQUIRED"):
            adapter.execute_one_date(manifest_path=manifest_path,
                plan_sha256=fixture_plan_sha, authorization_path=authorization,
                registry_root=registry, prefix_reference_path=prefix_path,
                repo=ROOT, live_authorized=False)

        # Rebind a fixture authorization to a consistently re-digested but
        # altered adapter source pin; production identity validation must fail.
        envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = envelope["manifest"]
        manifest["plan"]["source_pins"]["tools/workflow/historical_replay/sustain103_june27_one_date_successor_v110.py"] = "0" * 64
        manifest["plan_sha256"] = digest(manifest["plan"])
        manifest_path.write_bytes(canonical({"manifest": manifest, "sha256": digest(manifest)}) + b"\n")
        auth = json.loads(authorization.read_text(encoding="utf-8"))
        auth["scope"]["plan_sha256"] = manifest["plan_sha256"]
        auth["record_sha256"] = None
        auth["record_sha256"] = digest(auth)
        authorization.write_bytes(canonical(auth) + b"\n")
        with self.assertRaisesRegex(adapter.OneDateBlocked, "ONE_DATE_ADAPTER_SOURCE_PIN_MISMATCH"):
            adapter.validate_one_date_manifest(manifest_path=manifest_path,
                plan_sha256=manifest["plan_sha256"], authorization_path=authorization,
                registry_root=registry, prefix_reference_path=prefix_path, repo=ROOT)

    def test_conflicting_inherited_lease_record_fails_closed(self):
        from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v110 as adapter
        base, _registry, batch, _events = self.fixture()
        proof_path = ROOT / adapter.prefix_authority.PROOF_RELATIVE
        proof = json.loads(proof_path.read_text(encoding="utf-8"))
        lease_id = proof["entries"][0]["lease_id"]
        state_envelope = json.loads(STATE.read_text(encoding="utf-8"))
        state_envelope["state"]["leases"][lease_id] = {"status": "RUNNING", "owner": "foreign-fixture"}
        state_envelope["sha256"] = digest(state_envelope["state"])
        state_path = base / "state.json"
        state_path.write_bytes(canonical(state_envelope) + b"\n")
        destination = batch / "prefix.json"
        with self.assertRaisesRegex(adapter.OneDateBlocked, "ACCEPTED_PREFIX_PHYSICAL_EVIDENCE_INVALID"):
            adapter.create_production_prefix_reference(repo=ROOT,
                storage_state_path=state_path, destination=destination)
        self.assertFalse(destination.exists())

    def test_stale_or_corrupt_registry_fails_closed(self):
        for mode in ("truncate", "missing-evidence", "corrupt"):
            with self.subTest(mode=mode):
                _base, registry, batch, _events = self.fixture()
                sequence = "00000058" if mode == "missing-evidence" else "00000060"
                event = next(registry.glob(sequence + "_*.json"))
                if mode == "truncate":
                    event.unlink()
                elif mode == "missing-evidence":
                    event.unlink()
                else:
                    event.write_bytes(event.read_bytes() + b" ")
                result = self.cli(batch, registry)
                self.assertEqual(result.returncode, 2)
                self.assertIn('"decision": "BLOCKED"', result.stdout)
                self.assertFalse((batch / "batch_manifest_june27_successor_v110.json").exists())
                self.assertFalse((batch / "accepted_prefix_reference_v110.json").exists())

    def test_wrong_date_and_corrupt_preflight_fail_before_output(self):
        for mode in ("unsupported-date", "corrupt-envelope"):
            with self.subTest(mode=mode):
                _base, registry, batch, _events = self.fixture()
                path = batch / "batch_manifest.json"
                envelope = json.loads(path.read_text(encoding="utf-8"))
                if mode == "unsupported-date":
                    manifest = envelope["manifest"]
                    manifest["plan"]["dates"] = ["2023-06-28"]
                    manifest["plan_sha256"] = digest(manifest["plan"])
                    envelope = {"manifest": manifest, "sha256": digest(manifest)}
                    path.write_bytes(canonical(envelope) + b"\n")
                else:
                    path.write_bytes(path.read_bytes().replace(b"PREFLIGHT_READY", b"PREFLIGHT_BLOCKED", 1))
                result = self.cli(batch, registry)
                self.assertEqual(result.returncode, 2)
                self.assertIn('"decision": "BLOCKED"', result.stdout)
                self.assertFalse((batch / "batch_manifest_june27_successor_v110.json").exists())
                self.assertFalse((batch / "accepted_prefix_reference_v110.json").exists())


if __name__ == "__main__":
    unittest.main()
