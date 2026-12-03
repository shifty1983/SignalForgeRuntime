"""Isolated evidence-policy rehearsal. No human or canonical decisions."""
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import threading
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as c


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(c.canonical(value) + b'\n')


def make_fixture():
    root = ROOT / 'artifacts/srjpf' / ('recon_'+uuid.uuid4().hex[:10])
    root.mkdir(parents=True)
    write(root / 'fixture_only.json', c.MARKER)
    reg = root / 'registry'
    reg.mkdir()
    for p in (ROOT / 'workflow/governance/decision_registry_v100').glob('*.json'):
        shutil.copyfile(p, reg / p.name)
    return root, reg


def decision(root, kind, *, prior=None, scope=None):
    runtime = {'tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py':c.sha(Path(c.__file__))}
    s = {'fixture_only':True, 'production_authority_granted':False,
         'base_sequence':c.BASE_SEQUENCE, 'base_head':c.BASE_HEAD,
         'base_files_sha256':c.BASE_FILES_SHA, 'gap':copy.deepcopy(c.GAP),
         'runtime_sources':runtime, 'immutable_evidence':{}}
    if prior: s['prior_decision_sha256'] = prior['record_sha256']
    if kind == c.KINDS[2]:
        s.update(dates=[c.DATE], max_attempts=1, retry_dates=[], lineage_sequence=2,
                 parent_attempt_ids=[c.OLD_ATTEMPT,c.USED_ATTEMPT], attempt_id=uuid.uuid4().hex,
                 batch_id='j27_'+uuid.uuid4().hex[:10])
    if scope:s.update(scope)
    d={'record_type':'FIXTURE_OWNER_DECISION_NOT_PRODUCTION','decision_id':'FIXTURE-'+uuid.uuid4().hex,
       'decision_type':kind,'decision':'APPROVE','owner':{'identity':'FIXTURE_OWNER_NOT_HUMAN','fixture_only':True},
       'decided_at_utc':datetime.now(timezone.utc).isoformat(),'scope':s,'record_sha256':None}
    d['record_sha256']=c.digest(d)
    p=root/(kind+'.json'); write(p,d)
    return p,d


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.root,self.reg=make_fixture()
        self.before={p.name:c.sha(p) for p in self.reg.glob('*.json')}

    def tearDown(self):
        self.assertEqual(self.before,{n:c.sha(self.reg/n) for n in self.before})

    def chain(self):
        prior=None; records=[]
        for kind in c.KINDS:
            p,d=decision(self.root,kind,prior=prior)
            r=c.append_fixture_decision(self.reg,p,root=self.root)
            records.append((p,d)); prior=d
        return r,records

    def test_legacy_chain_reports_gap_without_claiming_parity(self):
        r=c.legacy_registry(self.reg)
        self.assertEqual(r['event_count'],78)
        self.assertTrue(r['event_integrity_verified'])
        self.assertFalse(r['historical_payload_verified'])
        self.assertEqual(r['unresolved_evidence'][0]['expected_sha256'],c.GAP_SHA)

    def test_isolated_full_administrative_sequence_and_idempotence(self):
        r,records=self.chain()
        self.assertEqual(r['event_count'],96)
        self.assertTrue(r['new_attempt_authorized'])
        self.assertFalse(r['historical_payload_verified'])
        r2=c.append_fixture_decision(self.reg,records[-1][0],root=self.root)
        self.assertEqual(r['head_sha256'],r2['head_sha256'])
        r3=c.append_fixture_decision(self.reg,records[0][0],root=self.root)
        self.assertEqual(r['head_sha256'],r3['head_sha256'])

    def test_policy_source_bootstrap_is_ordered_hash_bound_and_fixture_only(self):
        pp,pd=decision(self.root,c.KINDS[0])
        sp,sd=decision(self.root,c.KINDS[1],prior=pd)
        result=c.append_fixture_bootstrap(self.reg,pp,sp,root=self.root)
        self.assertEqual(result['event_count'],90)
        self.assertEqual(result['events'][78]['event_type'],'GATE_OPENED')
        self.assertEqual(result['events'][81]['event_type'],'OWNER_DECISION')
        self.assertEqual(result['events'][81]['decision_type'],'POLICY_ACCEPTANCE')
        self.assertEqual(result['events'][87]['decision_type'],'SOURCE_QUALIFICATION')
        self.assertTrue(result['forward_source_qualified'])
        self.assertFalse(result['historical_payload_verified'])
        self.assertTrue(result['fixture_only'])
        self.assertFalse(result['production_authority_granted'])
        self.assertFalse(result['canonical_write_performed'])
        replay=c.append_fixture_bootstrap(self.reg,pp,sp,root=self.root)
        self.assertEqual(result['head_sha256'],replay['head_sha256'])

    def test_bootstrap_pair_rejects_unbound_source_and_wrong_policy(self):
        pp,pd=decision(self.root,c.KINDS[0])
        sp,sd=decision(self.root,c.KINDS[1],prior=pd)
        sd['scope']['runtime_sources']={'AGENTS.md':c.sha(ROOT/'AGENTS.md')}
        sd['record_sha256']=c.digest({**sd,'record_sha256':None});write(sp,sd)
        with self.assertRaisesRegex(RuntimeError,'POLICY_SOURCE_BINDING_MISMATCH'):
            c.validate_recovery_bootstrap_pair(pp,sp,fixture_root_path=self.root)
        with self.assertRaisesRegex(RuntimeError,'FIXTURE_DECISION_NOT_PRODUCTION_AUTHORITY'):
            c.validate_owner_decision_record(pp,c.KINDS[0])

    def test_bootstrap_rejects_historical_hash_substitution_or_verified_claim(self):
        for key,value in [('expected_sha256','0'*64),('payload_verified',True)]:
            pp,pd=decision(self.root,c.KINDS[0])
            sp,sd=decision(self.root,c.KINDS[1],prior=pd)
            pd['scope']['gap'][key]=value
            pd['record_sha256']=c.digest({**pd,'record_sha256':None});write(pp,pd)
            sd['scope']['gap']=copy.deepcopy(pd['scope']['gap'])
            sd['scope']['prior_decision_sha256']=pd['record_sha256']
            sd['record_sha256']=c.digest({**sd,'record_sha256':None});write(sp,sd)
            with self.assertRaisesRegex(RuntimeError,'OWNER_SCOPE_INVALID'):
                c.append_fixture_bootstrap(self.reg,pp,sp,root=self.root)

    def test_source_append_interruption_recovers_exact_bootstrap_pair(self):
        pp,pd=decision(self.root,c.KINDS[0])
        sp,sd=decision(self.root,c.KINDS[1],prior=pd)
        def interrupt(stage):
            if stage=='after_pending_fsync_85':raise RuntimeError('SOURCE_INTERRUPT')
        with self.assertRaisesRegex(RuntimeError,'SOURCE_INTERRUPT'):
            c.append_fixture_bootstrap(self.reg,pp,sp,root=self.root,source_inject=interrupt)
        result=c.append_fixture_bootstrap(self.reg,pp,sp,root=self.root)
        self.assertEqual(result['event_count'],90)
        self.assertTrue(result['forward_source_qualified'])

    def test_conflicting_duplicate_policy_rejected_after_bootstrap(self):
        pp,pd=decision(self.root,c.KINDS[0])
        sp,sd=decision(self.root,c.KINDS[1],prior=pd)
        c.append_fixture_bootstrap(self.reg,pp,sp,root=self.root)
        other_record=copy.deepcopy(c.read(pp))
        other_record['decision_id']='FIXTURE-'+uuid.uuid4().hex
        other_record['record_sha256']=c.digest({**other_record,'record_sha256':None})
        other=self.root/'POLICY_DUPLICATE.json';write(other,other_record)
        with self.assertRaisesRegex(RuntimeError,'CONFLICTING_DECISION_REPLAY'):
            c.append_fixture_decision(self.reg,other,root=self.root)

    def test_production_schema_rejects_execution_authority_and_unaccepted_path(self):
        pp,pd=decision(self.root,c.KINDS[0])
        # A fixture record cannot be promoted by changing only its caller mode.
        with self.assertRaisesRegex(RuntimeError,'FIXTURE_DECISION_NOT_PRODUCTION_AUTHORITY'):
            c.validate_owner_decision_record(pp,c.KINDS[0],repo=ROOT)
        fake=copy.deepcopy(pd)
        fake.update(record_type='SIGNALFORGE_OWNER_GOVERNANCE_DECISION',record_version='v100',
                    decision_id='TEST-UNAUTHENTICATED-OWNER-DECISION')
        fake['owner']={'full_identity':'Tony Greener','stable_owner_identifier':'Tony Greener',
                       'role':'System Owner under adopted charter SHA-256 '+c.ACCEPTED_CHARTER_SHA,
                       'authority':'System Owner under adopted charter SHA-256 '+c.ACCEPTED_CHARTER_SHA}
        fake['scope'].update(fixture_only=False,operation=c.POLICY_OPERATION,
            scope_class='ADMINISTRATIVE_ONLY',production_authority_granted=False,
            historical_payload_verified=False,base_sequence=c.BASE_SEQUENCE,
            base_head=c.BASE_HEAD,base_files_sha256=c.BASE_FILES_SHA,gap=copy.deepcopy(c.GAP),
            permit_issuance_authorized=True,artifact_paths=[c.POLICY_PATH],
            evidence=[{'path':c.POLICY_PATH,'sha256':c.sha(ROOT/c.POLICY_PATH)}])
        fake['record_sha256']=c.digest({**fake,'record_sha256':None})
        fp=self.root/'synthetic_human.json';write(fp,fake)
        with self.assertRaisesRegex(RuntimeError,'UNSUPPORTED_EXECUTION_AUTHORITY'):
            c.validate_owner_decision_record(fp,c.KINDS[0],repo=ROOT)

    def test_wrong_owner_rejected(self):
        p,d=decision(self.root,c.KINDS[0]);d['owner']['identity']='Tony Greener'
        d['record_sha256']=c.digest({**d,'record_sha256':None});write(p,d)
        with self.assertRaisesRegex(RuntimeError,'OWNER_SCOPE'):c.append_fixture_decision(self.reg,p,root=self.root)

    def test_stale_predecessor_rejected(self):
        p,d=decision(self.root,c.KINDS[0],scope={'base_head':'0'*64})
        with self.assertRaisesRegex(RuntimeError,'OWNER_SCOPE'):c.append_fixture_decision(self.reg,p,root=self.root)

    def test_missing_marker_and_canonical_target_rejected(self):
        p,_=decision(self.root,c.KINDS[0]); (self.root/'fixture_only.json').write_bytes(b'{}')
        with self.assertRaisesRegex(RuntimeError,'FIXTURE_MARKER'):c.append_fixture_decision(self.reg,p,root=self.root)
        with self.assertRaisesRegex(RuntimeError,'ISOLATED_ROOT'):c.fixture_root(ROOT)

    def test_corrupt_original_event_rejected(self):
        # Another copied registry; teardown preserves our original copied prefix.
        other=self.root/'bad';shutil.copytree(self.reg,other)
        p=sorted(other.glob('*.json'))[38];p.write_bytes(p.read_bytes()+b' ')
        with self.assertRaisesRegex(RuntimeError,'EVENT_BYTES_CHANGED'):c.legacy_registry(other)

    def test_changed_declared_source_rejected(self):
        p,_=decision(self.root,c.KINDS[0],scope={'runtime_sources':{'AGENTS.md':'0'*64}})
        with self.assertRaisesRegex(RuntimeError,'QUALIFIED_SOURCE_CHANGED'):c.append_fixture_decision(self.reg,p,root=self.root)

    def test_unlisted_gap_substitution_rejected(self):
        p,d=decision(self.root,c.KINDS[0]); d['scope']['gap']['path']='elsewhere.json'
        d['record_sha256']=c.digest({**d,'record_sha256':None});write(p,d)
        with self.assertRaisesRegex(RuntimeError,'OWNER_SCOPE'):c.append_fixture_decision(self.reg,p,root=self.root)

    def test_interrupted_pending_append_recovers_exact_decision(self):
        p,_=decision(self.root,c.KINDS[0])
        def interrupt(stage):
            if stage=='after_pending_fsync_80':raise RuntimeError('INJECTED_INTERRUPT')
        with self.assertRaisesRegex(RuntimeError,'INJECTED_INTERRUPT'):
            c.append_fixture_decision(self.reg,p,root=self.root,inject=interrupt)
        r=c.append_fixture_decision(self.reg,p,root=self.root)
        self.assertEqual(r['event_count'],84)
        self.assertEqual(r['pending_write_count'],0)

    def test_concurrent_identical_decision_is_idempotent(self):
        p,_=decision(self.root,c.KINDS[0]); errors=[]; results=[]
        def run():
            try:results.append(c.append_fixture_decision(self.reg,p,root=self.root)['head_sha256'])
            except Exception as exc:errors.append(str(exc))
        threads=[threading.Thread(target=run) for _ in range(2)]
        for t in threads:t.start()
        for t in threads:t.join()
        self.assertFalse(errors,errors); self.assertEqual(len(set(results)),1)

    def test_interruption_after_publication_recovers_without_duplicate(self):
        p,_=decision(self.root,c.KINDS[0])
        def interrupt(stage):
            if stage=='after_publish_80':raise RuntimeError('PUBLISHED_INTERRUPT')
        with self.assertRaisesRegex(RuntimeError,'PUBLISHED_INTERRUPT'):
            c.append_fixture_decision(self.reg,p,root=self.root,inject=interrupt)
        result=c.append_fixture_decision(self.reg,p,root=self.root)
        self.assertEqual(result['event_count'],84)

    def test_gate_skipping_rejected(self):
        p,_=decision(self.root,c.KINDS[1])
        with self.assertRaisesRegex(RuntimeError,'GATE_SKIP'):c.append_fixture_decision(self.reg,p,root=self.root)

    def test_consumed_attempts_and_wrong_sequence_rejected(self):
        for attempt in [c.OLD_ATTEMPT,c.USED_ATTEMPT]:
            with self.assertRaisesRegex(RuntimeError,'NEW_LINEAGE'):
                c.check_lineage({'dates':[c.DATE],'max_attempts':1,'retry_dates':[],
                    'lineage_sequence':2,'parent_attempt_ids':[c.OLD_ATTEMPT,c.USED_ATTEMPT],
                    'attempt_id':attempt,'batch_id':'j27_new'})


if __name__=='__main__':unittest.main()
