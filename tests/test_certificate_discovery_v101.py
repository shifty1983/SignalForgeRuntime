"""Accepted certificate fixtures; no reconstruction, cleanup or lease mutation."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from tools.workflow.historical_replay import continuous_production_recovery_v101 as v


class DiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        q = v.accepted_qualification
        cls.selections = q.read(q.old.QUALIFICATION / 'canary_selection_and_bound_inputs_v102.json')
        cls.checks = q.read(q.old.QUALIFICATION / 'deterministic_replay_checks_v102.json')
        cls.row = next(r for r in v.accepted_batch.frozen_rows() if r['decision_date'] == '2021-08-16')
        cls.match = next(c for c in cls.selections if c['decision_date'] == '2021-08-13')
        cls.expected = q.frozen_payloads(cls.row)

    def test_complete_matching_certificates_qualify_despite_accepted_incomplete_certificate(self):
        self.assertEqual(v.resolve(self.row, self.selections, self.checks), self.expected)

    def test_unrelated_malformed_certificates_are_not_selected(self):
        malformed = [None, {}, {'decision_date': '2020-01-01', 'binding': None},
                     {'decision_date': '2020-01-02', 'binding': {}, 'metadata': 'invalid'}]
        self.assertEqual(v.resolve(self.row, self.selections + malformed, self.checks), self.expected)

    def test_incomplete_certificate_is_not_used_as_the_only_proof(self):
        certificate = copy.deepcopy(self.match)
        del certificate['binding']['forecast_binding']
        with self.assertRaisesRegex(RuntimeError, 'REQUIRES_TWO_PASS'):
            v.resolve(self.row, [certificate], self.checks)

    def test_malformed_requested_identity_is_rejected(self):
        row = copy.deepcopy(self.row)
        del row['binding']['forecast_binding']
        with self.assertRaises(KeyError):
            v.resolve(row, self.selections, self.checks)

    def test_requested_oracle_conflict_is_rejected(self):
        row = copy.deepcopy(self.row)
        row['binding']['stage12_sha256'] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'STAGE12_FROZEN_ORACLE_CONFLICT'):
            v.resolve(row, self.selections, self.checks)

    def test_selected_missing_proof_is_rejected(self):
        checks = [p for p in self.checks if p['decision_date'] != self.match['decision_date']]
        with self.assertRaisesRegex(RuntimeError, 'CERTIFICATE_UNPROVEN'):
            v.resolve(self.row, [self.match], checks)

    def test_selected_malformed_proof_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, 'CERTIFICATE_UNPROVEN'):
            v.resolve(self.row, [self.match], [{'decision_date': self.match['decision_date']}])

    def test_selected_non_deterministic_proof_cannot_be_hidden_by_another_valid_match(self):
        checks = copy.deepcopy(self.checks)
        next(p for p in checks if p['decision_date'] == self.match['decision_date'])['deterministic'] = False
        with self.assertRaisesRegex(RuntimeError, 'CERTIFICATE_UNPROVEN'):
            v.resolve(self.row, self.selections, checks)

    def test_selected_payload_hash_mismatch_is_rejected(self):
        checks = copy.deepcopy(self.checks)
        p = next(p for p in checks if p['decision_date'] == self.match['decision_date'])
        p['payload_file_sha256_replay2']['valuation_stage08_12.jsonl'] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'CERTIFICATE_UNPROVEN'):
            v.resolve(self.row, [self.match], checks)

    def test_selected_certificate_missing_output_authority_is_rejected(self):
        certificate = copy.deepcopy(self.match)
        del certificate['historical_manifest_record']['expected_stage12_sha256']
        with self.assertRaisesRegex(RuntimeError, 'CERTIFICATE_UNPROVEN'):
            v.resolve(self.row, [certificate], self.checks)

    def test_duplicate_certificates_remain_ambiguous(self):
        with self.assertRaisesRegex(RuntimeError, 'AMBIGUOUS'):
            v.resolve(self.row, self.selections + [self.match], self.checks)

    def test_duplicate_proofs_remain_ambiguous(self):
        with self.assertRaisesRegex(RuntimeError, 'AMBIGUOUS'):
            v.resolve(self.row, self.selections, self.checks + [self.checks[0]])

    def test_unrelated_malformed_proof_does_not_confer_authority_or_veto_valid_proof(self):
        self.assertEqual(v.resolve(self.row, self.selections, self.checks + [None, {}]), self.expected)

    def test_same_group_wrong_producer_remains_uncovered(self):
        row = copy.deepcopy(self.row)
        row['binding']['stage06_source_sha256'] = '0' * 64
        with self.assertRaisesRegex(RuntimeError, 'REQUIRES_TWO_PASS'):
            v.resolve(row, self.selections, self.checks)

    def test_changed_configuration_remains_uncovered(self):
        row = copy.deepcopy(self.row)
        row['metadata']['08_12_VALUATION.COMPLETE.json']['valuation_result']['scenario_nodes_per_candidate_horizon'] = 7
        with self.assertRaisesRegex(RuntimeError, 'REQUIRES_TWO_PASS'):
            v.resolve(row, self.selections, self.checks)

    def test_changed_serialization_remains_uncovered(self):
        row = copy.deepcopy(self.row)
        row['binding']['stage06_chain_storage_mode'] = 'raw_JSONL'
        with self.assertRaisesRegex(RuntimeError, 'REQUIRES_TWO_PASS'):
            v.resolve(row, self.selections, self.checks)

    def test_frozen_oracle_verifier_remains_mandatory(self):
        with patch.dict(v.qualification_globals, verify_oracle_metadata=Mock(side_effect=RuntimeError('ORACLE_CHANGED'))):
            with self.assertRaisesRegex(RuntimeError, 'ORACLE_CHANGED'):
                v.qualification('2021-08-16')

    def test_legacy_exact_date_two_pass_qualification_is_preserved(self):
        self.assertEqual(v.qualification('2022-06-27'),
                         v.accepted_qualification.qualification('2022-06-27'))

    def test_all_three_lifecycle_enforcement_sites_use_discovery_and_same_function_bodies(self):
        for name in ('reconstruct_once', 'accept_production_date', 'validate_receipt'):
            original = getattr(v.ImmutableReferenceQualifiedLifecycle, name)
            corrected = getattr(v.DiscoveryQualifiedLifecycle, name)
            self.assertIs(original.__code__, corrected.__code__)
            self.assertIs(corrected.__globals__['qualification'], v.qualification)
            self.assertEqual(original.__kwdefaults__, corrected.__kwdefaults__)

    def test_existing_receipts_keep_original_lifecycle(self):
        g = SimpleNamespace(snapshot=lambda: {'leases': {'lease': {'permit': {}}}})
        with patch.object(v, 'ImmutableReferenceQualifiedLifecycle', return_value='legacy') as constructor:
            self.assertEqual(v.receipt_lifecycle(g, 'lease', 'producer'), 'legacy')
            constructor.assert_called_once_with(g, 'lease', 'producer')

    def test_new_permits_use_discovery_lifecycle(self):
        g = SimpleNamespace(snapshot=lambda: {'leases': {'lease': {'permit': {'certificate_discovery_adapter_sha256': 'bound'}}}})
        with patch.object(v, 'DiscoveryQualifiedLifecycle', return_value='new') as constructor:
            self.assertEqual(v.receipt_lifecycle(g, 'lease', 'producer'), 'new')
            constructor.assert_called_once_with(g, 'lease', 'producer')

    def test_missing_or_mismatched_new_adapter_binding_is_rejected(self):
        def initialize(life, g, lease):
            life.g, life.lease, life.fixture = g, lease, False
        for permit in ({}, {'certificate_discovery_adapter_sha256': '0' * 64}):
            g = SimpleNamespace(snapshot=lambda: {'leases': {'lease': {'permit': permit}}})
            with patch.object(v.ImmutableReferenceQualifiedLifecycle, '__init__', initialize):
                with self.assertRaisesRegex(RuntimeError, 'ADAPTER_NOT_BOUND'):
                    v.DiscoveryQualifiedLifecycle(g, 'lease')

    def test_existing_controller_and_continuation_function_bodies_and_keyword_defaults_preserved(self):
        for name in ('__init__', 'execute', 'accept_worker', 'verify_complete'):
            a, b = getattr(v.accepted_batch.BatchController, name), getattr(v.batch.BatchController, name)
            self.assertIs(a.__code__, b.__code__)
            self.assertEqual(a.__kwdefaults__, b.__kwdefaults__)
        for name in ('advance', 'preflight', 'main'):
            self.assertIs(getattr(v.accepted_runner, name).__code__, getattr(v.continuation, name).__code__)

    def test_fresh_worker_uses_same_adapter_entry_point_and_exact_date(self):
        p = SimpleNamespace(stdout=['BATCH_WORKER_RESULT {"wall_seconds": 1}\n'], wait=lambda: 0)
        with patch.object(v.batch.subprocess, 'Popen', return_value=p) as popen:
            self.assertEqual(v.batch.fresh_worker(SimpleNamespace(root=Path('fixture')), 'lease', '2021-08-16', 'manifest'), {'wall_seconds': 1})
        command = popen.call_args.args[0]
        self.assertEqual(command[2], v.__file__)
        self.assertEqual(command[-2:], ['--date', '2021-08-16'])
        self.assertIn('--worker', command)

    def test_controller_preflight_pins_discovery_without_reserving_or_executing(self):
        class G:
            policy = SimpleNamespace(sha256='fixture', stop_budget=64 * 1024**2)
            def snapshot(self): return {'leases': {}}
        with patch.object(v.batch, 'verify_predecessor', return_value=({'path': 'fixture', 'sha256': 'fixture'}, {})), \
             patch.object(v.batch, 'frozen_rows', return_value=[self.row]), \
             patch.object(v.batch, 'verified_accepted_dates', return_value={}), \
             patch.object(v.batch, 'capacity_evidence', return_value={'capacity_passed': True}):
            manifest = v.batch.preflight('discovery_fixture', 1, G())
        self.assertEqual(manifest['blockers'], [])
        self.assertIsNone(manifest['lease'])
        self.assertFalse(manifest['recovery_executed'])
        self.assertEqual(manifest['plan']['permit']['certificate_discovery_adapter_sha256'], v.sha(Path(v.__file__)))
        self.assertEqual(manifest['plan']['permit']['controller_sha256'], v.sha(Path(v.__file__)))
        self.assertEqual(manifest['plan_sha256'], v.batch.digest(manifest['plan']))

    def test_accepted_modules_and_original_discovery_are_not_monkeypatched(self):
        self.assertIs(v.accepted_runner.b, v.accepted_batch)
        self.assertIs(v.accepted_batch.qualification, v.accepted_qualification.qualification)
        self.assertIsNot(v.accepted_qualification.resolve, v.resolve)
        v.verify_sources()

    def test_accepted_source_drift_fails_closed(self):
        with patch.object(v, 'sha', return_value='0' * 64):
            with self.assertRaisesRegex(RuntimeError, 'SOURCE_CHANGED'):
                v.verify_sources()


if __name__ == '__main__':
    unittest.main(verbosity=2)
