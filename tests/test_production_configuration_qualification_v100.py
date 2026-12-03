"""Qualification seam regressions; no historical execution or native mutation."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from tools.workflow.historical_replay import production_configuration_qualification_v100 as q
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as b


class QualificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.selections=q.read(q.old.QUALIFICATION/'canary_selection_and_bound_inputs_v102.json')
        cls.checks=q.read(q.old.QUALIFICATION/'deterministic_replay_checks_v102.json')
        cls.rows={}
        with (q.base.DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl').open(encoding='utf-8-sig') as f:
            for line in f:
                r=json.loads(line)
                if r['decision_date'] in ('2021-08-04','2021-08-05'):cls.rows[r['decision_date']]=r

    def test_august_4_own_oracles(self):
        expected=q.qualification('2021-08-04')
        self.assertEqual(expected['valuation_stage08_12.jsonl'],self.rows['2021-08-04']['binding']['stage12_sha256'])
        self.assertNotEqual(expected,self.checks[0]['payload_file_sha256_replay1'])

    def test_august_5_own_oracles(self):
        self.assertEqual(q.qualification('2021-08-05')['pareto_dispositions.jsonl'],
                         self.rows['2021-08-05']['binding']['stage13_sha256'])

    def test_valid_exact_configuration_reuse(self):
        self.assertEqual(q.resolve(self.rows['2021-08-04'],self.selections,self.checks),q.frozen_payloads(self.rows['2021-08-04']))

    def test_same_group_wrong_producer_rejected(self):
        r=copy.deepcopy(self.rows['2021-08-04']);r['binding']['stage06_source_sha256']='0'*64
        with self.assertRaisesRegex(RuntimeError,'REQUIRES_TWO_PASS'):q.resolve(r,self.selections,self.checks)

    def test_different_configuration_rejected(self):
        r=copy.deepcopy(self.rows['2021-08-04']);r['metadata']['08_12_VALUATION.COMPLETE.json']['valuation_result']['scenario_nodes_per_candidate_horizon']=7
        with self.assertRaisesRegex(RuntimeError,'REQUIRES_TWO_PASS'):q.resolve(r,self.selections,self.checks)

    def test_different_serialization_rejected(self):
        r=copy.deepcopy(self.rows['2021-08-04']);r['binding']['stage06_chain_storage_mode']='zstd'
        with self.assertRaisesRegex(RuntimeError,'REQUIRES_TWO_PASS'):q.resolve(r,self.selections,self.checks)

    def test_missing_oracle_evidence_rejected(self):
        r=copy.deepcopy(self.rows['2021-08-04']);del r['metadata']['13_PARETO_RETENTION.COMPLETE.json']
        with self.assertRaises(KeyError):q.resolve(r,self.selections,self.checks)

    def test_missing_public_oracle_evidence_is_explicit_blocker(self):
        with patch.object(q,'verify_oracle_metadata',side_effect=KeyError('missing oracle')):
            with self.assertRaisesRegex(RuntimeError,'EVIDENCE_MISSING'):q.qualification('2021-08-04')

    def test_conflicting_oracle_rejected(self):
        r=copy.deepcopy(self.rows['2021-08-04']);r['historical_manifest_record']['expected_stage12_sha256']='0'*64
        with self.assertRaisesRegex(RuntimeError,'ORACLE_CONFLICT'):q.resolve(r,self.selections,self.checks)

    def test_ambiguous_certificate_rejected(self):
        with self.assertRaisesRegex(RuntimeError,'AMBIGUOUS'):q.resolve(self.rows['2021-08-04'],self.selections+[self.selections[0]],self.checks)

    def test_non_deterministic_certificate_rejected(self):
        checks=copy.deepcopy(self.checks);checks[0]['deterministic']=False
        with self.assertRaisesRegex(RuntimeError,'CERTIFICATE_UNPROVEN'):q.resolve(self.rows['2021-08-04'],self.selections,checks)

    def test_all_runtime_enforcement_sites_rebound(self):
        for name in ('reconstruct_once','accept_production_date','validate_receipt'):
            method=getattr(q.ConfigurationQualifiedRecoveryLifecycle,name)
            self.assertIs(method.__code__,getattr(q.old.ProductionRecoveryLifecycle,name).__code__)
            self.assertIs(method.__globals__['qualification'],q.qualification)
        self.assertIsNot(q.old.qualification,q.qualification)

    def test_controller_preflight_uses_resolver_without_reservation(self):
        class G:
            class Policy:
                sha256='fixture';stop_budget=64*1024**2
            policy=Policy()
            def snapshot(self):return {'leases':{}}
        with patch.object(b,'verify_predecessor',return_value=({'path':'fixture','sha256':'fixture'},{})), \
             patch.object(b,'frozen_rows',return_value=list(self.rows.values())), \
             patch.object(b,'verified_accepted_dates',return_value={}), \
             patch.object(b,'capacity_evidence',return_value={'capacity_passed':True}):
            result=b.preflight('qualification_test',2,G())
        self.assertEqual(result['blockers'],[])
        self.assertEqual(result['selected_dates'],['2021-08-04','2021-08-05'])
        self.assertIsNone(result['lease']);self.assertFalse(result['recovery_executed'])
        self.assertIn('qualification_resolver_sha256',result['plan']['permit'])


if __name__=='__main__':unittest.main(verbosity=2)
