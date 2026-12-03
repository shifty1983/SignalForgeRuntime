from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
sys.dont_write_bytecode = True

from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v102 as resolver
from tools.workflow.governance import signalforge_admin_registry_successor_v103 as registry
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v100 as base_resolver


class PredecessorPinCompatibilityV104Tests(unittest.TestCase):
    def setUp(self):
        import importlib
        fixture_module = importlib.import_module(
            "tests.test_sustain103_june27_retirement_source_gate_v103")
        self.fixture = fixture_module.RetirementSourceGateTests()
        self.fixture.setUp()
        registry.append_source_qualification(self.fixture.registry,
            self.fixture.decision_path, repo=ROOT)
        self.mapping = resolver.effective_source_map(
            registry_root=self.fixture.registry, repo=ROOT)

    def tearDown(self):
        self.fixture.tearDown()

    def test_complete_predecessor_inventory_has_only_two_accepted_source_transitions(self):
        package = batch.read(batch.PREDECESSOR / "package_manifest_verified_v100.json")
        protected = batch.read(batch.PREDECESSOR / "batch_authority_inventory.json")["protected_hashes"]
        source_pins = {name: value for name, value in protected.items()
                       if name.startswith(("src\\", "src/", "tools\\workflow\\historical_replay\\",
                                           "tools/workflow/historical_replay/")) and name.endswith(".py")}
        source_pins.update(package["sources"])
        comparisons = dict(source_pins)
        comparisons.update(package["evidence"])
        classifications = {}
        transitions = {
            row["path"].replace("\\", "/"): row
            for row in self.mapping["effective_entries"]
        }
        for name, expected in comparisons.items():
            current = batch.sha(ROOT / name)
            key = name.replace("\\", "/")
            if current == expected:
                classifications[name] = "HISTORICAL_PIN_MATCH"
                continue
            row = transitions.get(key)
            self.assertIsNotNone(row, f"unqualified source change: {name}")
            self.assertEqual(row["historical_sha256"], expected, name)
            self.assertEqual(row["effective_sha256"], current, name)
            self.assertFalse(self.mapping["production_authority_granted"])
            classifications[name] = row["authority"]

        self.assertEqual(len(classifications), 109)
        self.assertEqual(sum(v == "HISTORICAL_PIN_MATCH" for v in classifications.values()), 107)
        self.assertEqual(classifications[
            "src\\signalforge\\runtime\\storage_governance_v100.py"],
            "GATE547_EXACT_STORAGE_AMENDMENT")
        self.assertEqual(classifications[
            "tests\\test_production_recovery_execution_v100.py"],
            "GATE536_QUALIFICATION_TEST_DEPENDENCY_ONLY")

        reference, effective_pins = batch.verify_predecessor(
            registry_root=self.fixture.registry,
            batch_id="sustain103-june27-canary", max_dates=1)
        self.assertEqual(len(effective_pins), len(source_pins) + 2)
        self.assertEqual(effective_pins[
            "src\\signalforge\\runtime\\storage_governance_v100.py"],
            transitions["src/signalforge/runtime/storage_governance_v100.py"]["effective_sha256"])
        self.assertEqual(effective_pins[
            "tests\\test_production_recovery_execution_v100.py"],
            transitions["tests/test_production_recovery_execution_v100.py"]["effective_sha256"])
        by_path = {row["source_path"]: row
                   for row in reference["qualified_predecessor_source_transitions"]}
        self.assertEqual(set(by_path), {
            "src/signalforge/runtime/storage_governance_v100.py",
            "tests/test_production_recovery_execution_v100.py",
        })
        self.assertEqual(by_path[
            "tests/test_production_recovery_execution_v100.py"]["authority"],
            "GATE536_QUALIFICATION_TEST_DEPENDENCY_ONLY")
        self.assertEqual(by_path[
            "tests/test_production_recovery_execution_v100.py"]["application_scope"],
            "PREDECESSOR_PIN_VERIFICATION_ONLY")
        self.assertEqual(reference["successor_source_transition"]["source_path"],
                         batch.qualified_successor_sources.CONTROLLER)

    def test_gate536_and_gate547_transitions_are_limited_to_exact_one_date_preflight(self):
        cases = (
            ("tests/test_production_recovery_execution_v100.py",
             base_resolver.GATE536_TEST_OLD_SHA256),
            ("src/signalforge/runtime/storage_governance_v100.py",
             base_resolver.gate547.OLD_SHA),
        )
        for name, old_hash in cases:
            with self.subTest(name=name):
                with self.assertRaisesRegex(RuntimeError, "QUALIFIED_PREDECESSOR_TRANSITION_SCOPE_INVALID"):
                    batch._effective_predecessor_pin(name, old_hash,
                        registry_root=self.fixture.registry,
                        batch_id="sustain103_0056", max_dates=1)
                with self.assertRaisesRegex(RuntimeError, "QUALIFIED_PREDECESSOR_TRANSITION_SCOPE_INVALID"):
                    batch._effective_predecessor_pin(name, old_hash,
                        registry_root=self.fixture.registry,
                        batch_id="sustain103-june27-canary", max_dates=5)
                with self.assertRaisesRegex(RuntimeError, "PREFLIGHT_ONLY"):
                    batch._effective_predecessor_pin(name, old_hash,
                        registry_root=self.fixture.registry,
                        batch_id="sustain103-june27-canary", max_dates=1,
                        lease_id="2b50fecb297b4d40bceb468eda1d5284")

    def test_wrong_hash_unrelated_source_and_corrupt_registry_are_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "QUALIFIED_PREDECESSOR_SOURCE_TRANSITION_MISMATCH"):
            batch._effective_predecessor_pin(
                "tests/test_production_recovery_execution_v100.py", "0" * 64,
                registry_root=self.fixture.registry,
                batch_id="sustain103-june27-canary", max_dates=1)

        unrelated = "src/signalforge/runtime/storage_governance_v100.py"
        original_sha = batch.sha
        with patch.object(batch, "sha", side_effect=lambda path:
                          "f" * 64 if Path(path).resolve() == (ROOT / unrelated).resolve()
                          else original_sha(path)):
            with self.assertRaisesRegex(RuntimeError, "QUALIFIED_PREDECESSOR_SOURCE_TRANSITION_MISMATCH"):
                batch._effective_predecessor_pin(
                    unrelated, base_resolver.gate547.OLD_SHA,
                    registry_root=self.fixture.registry,
                    batch_id="sustain103-june27-canary", max_dates=1)

        event = sorted(self.fixture.registry.glob("000000*.json"))[-1]
        event.write_bytes(event.read_bytes() + b" ")
        with self.assertRaises(RuntimeError):
            batch._effective_predecessor_pin(
                "tests/test_production_recovery_execution_v100.py",
                base_resolver.GATE536_TEST_OLD_SHA256,
                registry_root=self.fixture.registry,
                batch_id="sustain103-june27-canary", max_dates=1)

    def test_windows_subprocess_runs_real_cli_main_and_full_predecessor_inventory(self):
        design = self.fixture.work / "design_cli"
        design.mkdir()
        manifest = design / "bulk_recovery_manifest_v100.jsonl"
        calls = design / "frozen_reconstruction_call_inputs_v100.jsonl"
        manifest.write_text("isolated fixture manifest\n", encoding="utf-8")
        calls.write_text("isolated fixture calls\n", encoding="utf-8")
        state = self.fixture.work / "storage_cli"
        out = self.fixture.work / "out_cli"
        harness = r'''import json,sys
from pathlib import Path
root=Path.cwd(); sys.path[:0]=[str(root),str(root/'src')]
from unittest.mock import patch
from signalforge.runtime.storage_governance_v100 import GIB
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as b
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v102 as r
registry=Path(sys.argv[1]); state=Path(sys.argv[2]); out=Path(sys.argv[3]); design=Path(sys.argv[4])
original_map=b.qualified_successor_sources.effective_source_map
def accepted_map(*,registry_root=None,repo=None):
    return original_map(registry_root=registry,repo=root)
rows=[{'decision_date':'2023-06-26','binding':{'fixture':'accepted'}},
      {'decision_date':'2023-06-27','binding':{'fixture':'june27'}},
      {'decision_date':'2023-06-28','binding':{'fixture':'later'}}]
original_verify=b.verify_predecessor
def scoped_verify():
    return original_verify(registry_root=registry)
def emit(manifest,failure=None):
    print(json.dumps({'phase':manifest.get('phase'),'selected_dates':manifest.get('selected_dates'),
                      'lease':manifest.get('lease'),'recovery_executed':manifest.get('recovery_executed'),
                      'plan_sha256':manifest.get('plan_sha256'),'failure':failure},sort_keys=True))
    return 0 if failure is None else 1
gov=DispositionVolumeGovernance(state,fixture_mode=True,free_provider=lambda:200*GIB)
with patch.object(b,'OUT',out), patch.object(b,'state_governance',return_value=gov), \
     patch.object(b,'verify_predecessor',side_effect=scoped_verify), \
     patch.object(b.qualified_successor_sources,'effective_source_map',side_effect=accepted_map), \
     patch.object(b,'frozen_rows',return_value=rows), \
     patch.object(b,'verified_accepted_dates',return_value={'2023-06-26':{'kind':'FIXTURE_ACCEPTED'}}), \
     patch.object(b,'qualification',return_value={'fixture_payload':'a'*64}), \
     patch.object(b,'capacity_evidence',return_value={'capacity_passed':True,'available_bytes':200*GIB,
          'required_free_bytes':160*GIB,'peak_reservation_bytes':12*GIB,'retained_cap_bytes':2*GIB,
          'date_cap_bytes':10*GIB,'hard_floor_bytes':70*GIB,'reserve_bytes':5*GIB,
          'margin_bytes':GIB,'control_allowance_bytes':32*1024*1024,
          'new_stop_budget_bytes':64*1024*1024,'held_reservations_bytes':0,'open_lease_count':0}), \
     patch.object(b.base,'DESIGN',design), patch.object(b.base,'MANIFEST_SHA',b.sha(design/'bulk_recovery_manifest_v100.jsonl')), \
     patch.object(b.base,'CALLS_SHA',b.sha(design/'frozen_reconstruction_call_inputs_v100.jsonl')), \
     patch.object(b,'terminal',side_effect=emit):
    sys.argv=['capacity_capped_production_recovery_batch_v100.py','--preflight','--batch-id',
              'sustain103-june27-canary','--max-dates','1']
    raise SystemExit(b.main())
'''
        completed = subprocess.run(
            [sys.executable, "-B", "-c", harness,
             str(self.fixture.registry), str(state), str(out), str(design)],
            cwd=ROOT, capture_output=True, text=True, timeout=90)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        result = json.loads(completed.stdout.strip().splitlines()[-1])
        self.assertEqual(result["phase"], "PREFLIGHT_READY")
        self.assertEqual(result["selected_dates"], ["2023-06-27"])
        self.assertIsNone(result["lease"])
        self.assertFalse(result["recovery_executed"])
        saved = json.loads((out / "batches/sustain103-june27-canary/batch_manifest.json").read_text())
        plan = saved["manifest"]["plan"]
        self.assertEqual(plan["dates"], ["2023-06-27"])
        self.assertFalse(plan["whole_history_authorized"])
        self.assertEqual(plan["permit"]["max_attempts"], 1)
        self.assertEqual(plan["permit"]["retry_dates"], [])
        self.assertIsNone(saved["manifest"]["lease"])


if __name__ == "__main__":
    unittest.main()
