"""Engineering admission and read-only original historical receipt regression."""
from __future__ import annotations
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import types
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from tests import test_sustain103_recovery_runtime_candidate_v100 as fixture_support
from tests.test_sustain103_recovery_reconciliation_candidate_v100 import decision,write
from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as c
from tools.workflow.governance import sustain103_recovery_authority_candidate_v100 as authority
from tools.workflow.historical_replay import sustain103_recovery_runtime_candidate_v100 as runtime
from tools.workflow.historical_replay import sustain103_recovery_preflight_candidate_v100 as preflight_adapter
from tools.workflow.historical_replay import sustain103_exceptional_successor_interfaces_v101 as prefix
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
from signalforge.runtime.storage_governance_v100 import NativeFile,process_identity
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance
from tests import sustain103_recovery_admission_harness_v100 as harness

ENTRY=Path(harness.__file__).resolve()
PREPARED=ROOT/'artifacts/current_run/sustain103_v112_june27_preparation/batches/sustain103-june27-canary/batch_manifest_june27_successor_v110.json'
PREFIX=PREPARED.with_name('accepted_prefix_reference_v110.json')


class EngineeringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        foundation=fixture_support.RuntimeTests();foundation.setUp()
        cls.foundation=foundation;cls.root=foundation.root;cls.registry=foundation.registry;cls.g=foundation.g
        inventory=json.loads((ROOT/'artifacts/srjpf/v112_final_20261030/source_inventory_v112.json').read_bytes())
        sources={r['path']:r['sha256'] for r in inventory['sources']}
        for module in (c,runtime,harness,authority,preflight_adapter):
            p=Path(module.__file__).resolve();sources[p.relative_to(ROOT).as_posix()]=c.sha(p)
        sources[Path(__file__).resolve().relative_to(ROOT).as_posix()]=c.sha(__file__)
        for p in (
            ROOT/'docs/governance/sustain103_evidence_reconciliation_candidate_v100.md',
            ROOT/'tests/test_sustain103_recovery_reconciliation_candidate_v100.py',
            ROOT/'tests/test_sustain103_recovery_runtime_candidate_v100.py',
            ROOT/'tools/workflow/historical_replay/sustain103_recovery_runtime_candidate_v100.py',
            ROOT/'tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py',
        ):
            sources[p.relative_to(ROOT).as_posix()]=c.sha(p)
        policy_path,policy=decision(cls.root,c.KINDS[0],scope={'runtime_sources':sources})
        source_path,source=decision(cls.root,c.KINDS[1],prior=policy,scope={'runtime_sources':sources})
        checked=c.append_fixture_bootstrap(cls.registry,policy_path,source_path,root=cls.root)
        decision_records=[policy,source]
        prior=source
        kind=c.KINDS[2]
        p,d=decision(cls.root,kind,prior=prior,scope={'runtime_sources':sources})
        if kind == c.KINDS[2]:
            d['scope'].update({
                    'batch_id':'s103-j27x2-'+uuid.uuid4().hex[:8],
                    'exception_attempt_id':d['scope']['attempt_id'],
                    'exception_attempt_sequence':2,
                    'historical_date':c.DATE, 'dates':[c.DATE], 'hard_stop_after_date':c.DATE,
                    'forbidden_next_date':'2023-06-28',
                    'original_failed_attempt_id':c.OLD_ATTEMPT,
                    'failed_attempt_id':c.OLD_ATTEMPT,
                    'failed_phase':'UNKNOWN_PHASE',
                    'ordinary_attempt_count':1,
                    'source_qualification_decision_sha256':source['record_sha256'],
                    'policy_decision_sha256':policy['record_sha256'],
                    'runtime_source_set_sha256':c.digest(sources),
                    'accepted_prefix_proof_sha256':'0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a',
                    'effective_source_map_sha256':'a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4',
                    'original_attempt_reclassified':False,
                    'execution_authority_granted':False,
                    'successor_lease_created':False,
                    'permit_issued':False,
            })
            d['record_sha256']=c.digest({**d,'record_sha256':None})
            write(p,d)
        checked=c.append_fixture_decision(cls.registry,p,root=cls.root)
        decision_records.append(d)
        cls.scope=checked['decisions'][2]['scope']
        cls.exception_event=checked['events'][-3]
        cls.exception_record=checked['decisions'][2]
        cls.registry_hashes={p.name:c.sha(p) for p in cls.registry.glob('*.json')}
        write(cls.root/'engineering_registry_result.json',{
            'fixture_only':True,'events':checked['event_count'],'head':checked['head_sha256'],
            'historical_payload_verified':False,'sources':sources})

    def setUp(self):
        case=self.root/'cases'/uuid.uuid4().hex[:8];case.mkdir(parents=True)
        self.case=case;state=case/'state';state.mkdir()
        envelope=json.loads(self.foundation.g.state_path.read_bytes())
        for item in envelope['state']['leases'].values():
            ref=item.get('closed_archive')
            if ref:
                old=Path(ref['path']);new=state/'closed_leases'/old.name
                new.parent.mkdir(exist_ok=True);shutil.copyfile(old,new);ref['path']=str(new)
        for ref in envelope['state'].get('failed_lease_retirements',{}).values():
            old=Path(ref['path']);new=state/'failed_retirements'/old.name
            new.parent.mkdir(exist_ok=True);shutil.copyfile(old,new);ref['path']=str(new)
            with NativeFile(new,state) as handle:ref['file_id']=handle.info['file_id']
        envelope['sha256']=c.digest(envelope['state']);write(state/'admission_state_v100.json',envelope)
        self.before=c.sha(state/'admission_state_v100.json')
        manifest=json.loads(PREPARED.read_bytes())['manifest']
        plan=manifest['plan'];p=plan['permit']
        plan['plan_scope']='FIXTURE_ENGINEERING_ONLY';plan['batch_id']=self.scope['batch_id']
        plan['owned_root']=str(case/'owned')
        p.update(run_id='capacity_capped_v100_'+self.scope['batch_id'],
            controller_path=str(ENTRY),controller_sha256=c.sha(ENTRY),
            exception_attempt_id=self.scope['attempt_id'],lineage_sequence=2,
            parent_attempt_ids=self.scope['parent_attempt_ids'],expires_epoch=int(time.time())+3600,
            exceptional_owner_decision_sha256=self.exception_record['record_sha256'],
            exceptional_decision_event_sha256=self.exception_event['record_sha256'])
        plan['source_pins'][ENTRY.relative_to(ROOT).as_posix()]=c.sha(ENTRY)
        plan['permit_sha256']=c.digest(p)
        manifest.update(phase='PREFLIGHT_READY',lease=None,active_date=None,completed={},blockers=[],
            failure=None,recovery_executed=False,plan_sha256=c.digest(plan))
        self.manifest_path=case/'out/batches'/self.scope['batch_id']/'batch.json'
        write(self.manifest_path,{'manifest':manifest,'sha256':c.digest(manifest)})
        pref=case/'prefix.json';shutil.copyfile(PREFIX,pref)
        bindings={'dates':[c.DATE],'max_dates':1,'hard_stop_before':'2023-06-28',
            'plan_sha256':c.digest(plan),'permit_sha256':c.digest(p),'prefix_file_sha256':c.sha(pref),
            'attempt_id':self.scope['attempt_id']}
        pp,pd=decision(case,'PERMIT_ISSUANCE',scope={**bindings,'permit_issuance_authorized':True})
        lp,ld=decision(case,'LIVE_PRODUCTION_CONTINUATION',scope={**bindings,
            'simulated_live_continuation_authorized':True,'permit_issuance_decision_path':str(pp.resolve()),
            'permit_issuance_decision_sha256':c.sha(pp)})
        self.config={'fixture_root':str(self.root),'case_root':str(case),'state_root':str(state),
            'registry_path':str(self.registry),'manifest_path':str(self.manifest_path),'mode':'after_attach',
            'prefix_path':str(pref),'permit_record':str(pp),'live_record':str(lp)}
        self.config_path=case/'config.json';write(self.config_path,self.config)

    def tearDown(self):
        self.assertEqual(self.registry_hashes,{p.name:c.sha(p) for p in self.registry.glob('*.json')})
        runtime.verify_operational_state(Path(self.config['state_root'])/'admission_state_v100.json',
            self.foundation.observation,root=self.root)

    def run_cli(self,*,mode='after_attach',resume=False,extra=None):
        self.config['mode']=mode;write(self.config_path,self.config)
        args=[sys.executable,'-B',str(ENTRY),'execute','--config',str(self.config_path)]
        if resume:args.append('--resume')
        if extra:args.extend(extra)
        result=subprocess.run(args,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
        number=len(list(self.case.glob('cli_*.json')))
        write(self.case/f'cli_{number}.json',{'command':args,'exit_code':result.returncode,'output':result.stdout})
        return result

    def state(self):return json.loads((Path(self.config['state_root'])/'admission_state_v100.json').read_bytes())['state']

    def admitted(self):
        m=batch.load_manifest(self.manifest_path)
        return m,self.state()['leases'][m['lease']]

    def test_fresh_controller_worker_failure_before_attachment(self):
        r=self.run_cli(mode='before_attach');self.assertEqual(r.returncode,1,r.stdout)
        m,l=self.admitted();self.assertEqual(m['phase'],'FAILED_BLOCKED')
        self.assertIn('HISTORICAL_WORKER_FAILED:7',l['error']['detail'])
        self.assertEqual(l['workers'],[])
        self.assertEqual(l['dates'][c.DATE]['attempt_id'],self.scope['attempt_id'])
        self.assertEqual(l['dates'][c.DATE]['attempts'],1)
        self.assertIn('"returncode": 1',r.stdout)

    def test_fresh_worker_attachment_and_original_reconstruction_guard(self):
        r=self.run_cli();self.assertEqual(r.returncode,1,r.stdout)
        m,l=self.admitted();self.assertEqual(len(l['workers']),1)
        self.assertNotEqual(l['owner']['pid'],l['workers'][0]['pid'])
        self.assertTrue(l['workers'][0]['start'])
        self.assertIn('HISTORICAL_WORKER_FAILED:8',l['error']['detail'])
        self.assertIn('REAL_FROZEN_WORKER_REQUIRED',l['error']['detail'])
        self.assertEqual(l['accounting'],{});self.assertIsNone(l['publication'])
        self.assertEqual(m['completed'],{});self.assertFalse((self.case/'owned/accepted').exists())
        rows=[json.loads(x) for x in (self.case/'processes.jsonl').read_text().splitlines()]
        life=[x for x in rows if x['kind']=='ORIGINAL_LIFECYCLE_CONSTRUCTED']
        self.assertEqual(len(life),1)
        self.assertEqual(life[0]['identity'],l['workers'][0])
        self.assertTrue(all(x['interpreter']==sys.executable and x['zstandard'] for x in rows))

    def test_interruption_reconciliation_never_retries_or_launches_worker(self):
        first=self.run_cli(mode='interrupt_after_reservation');self.assertEqual(first.returncode,73,first.stdout)
        m,l=self.admitted();self.assertEqual(m['phase'],'RUNNING');self.assertEqual(l['workers'],[])
        second=self.run_cli(mode='interrupt_after_reservation',resume=True)
        self.assertEqual(second.returncode,1,second.stdout)
        m,l=self.admitted();self.assertEqual(m['phase'],'FAILED_BLOCKED')
        self.assertEqual(l['dates'][c.DATE]['attempts'],1);self.assertEqual(l['workers'],[])
        before=c.sha(Path(self.config['state_root'])/'admission_state_v100.json')
        third=self.run_cli(mode='interrupt_after_reservation',resume=True)
        self.assertEqual(third.returncode,1,third.stdout)
        self.assertEqual(before,c.sha(Path(self.config['state_root'])/'admission_state_v100.json'))
        self.assertIn('FAILED_EVIDENCE_REQUIRES_SEPARATE_DISPOSITION',third.stdout)

    def test_wrong_owner_permit_binding_blocks_before_admission(self):
        p=Path(self.config['live_record']);d=c.read(p);d['scope']['permit_sha256']='0'*64
        d['record_sha256']=c.digest({**d,'record_sha256':None});write(p,d)
        r=self.run_cli();self.assertNotEqual(r.returncode,0,r.stdout)
        self.assertIn('OWNER_PAIR_BINDING_INVALID',r.stdout)
        self.assertEqual(self.before,c.sha(Path(self.config['state_root'])/'admission_state_v100.json'))
        self.assertIsNone(batch.load_manifest(self.manifest_path)['lease'])

    def test_unauthorized_storage_and_worker_date_fail_closed(self):
        self.config['state_root']=str(ROOT/'artifacts/storage_governance/3638523009')
        r=self.run_cli();self.assertNotEqual(r.returncode,0,r.stdout)
        self.assertIn('FIXTURE_MODE_OR_STATE_INVALID',r.stdout)
        self.config['state_root']=str(self.case/'state')
        r=subprocess.run([sys.executable,'-B',str(ENTRY),'--worker','--batch',str(self.manifest_path),
            '--state',self.config['state_root'],'--lease',uuid.uuid4().hex,'--date','2023-06-28'],
            cwd=ROOT,capture_output=True,text=True,timeout=30)
        self.assertNotEqual(r.returncode,0);self.assertIn('WORKER_SCOPE_INVALID',r.stdout)

    def test_consolidated_review_keeps_authority_and_production_gaps_explicit(self):
        # The canonical owner-record consumer is now implemented. The fixture
        # verifier remains fixture-root-only, and live acceptance remains gated.
        with self.assertRaisesRegex(RuntimeError,'ISOLATED_ROOT_REQUIRED'):
            c.verify_registry(ROOT/'workflow/governance/decision_registry_v100',root=ROOT)
        source_path=ROOT/'artifacts/current_run/sustain103_v112_source_qualification_v100/owner_source_qualification_v112_v2.json'
        exception_path=ROOT/'artifacts/current_run/sustain103_june27_exceptional_attempt_authorization_v101/exceptional_attempt_owner_decision_v100_corrected.json'
        source_decision=authority.verify_accepted_owner_decision(source_path,'SOURCE_QUALIFICATION')
        exception_decision=authority.verify_accepted_owner_decision(exception_path,'EXCEPTIONAL_ATTEMPT_AUTHORIZATION')
        self.assertFalse(source_decision['historical_payload_verified'])
        self.assertFalse(exception_decision['decision']['scope']['execution_authority_granted'])
        verified=c.verify_registry(self.registry,root=self.root)
        mapping=runtime.legacy_source_map(verified)
        source=types.SimpleNamespace(effective_source_map=lambda **kwargs:mapping,
                                    BASE_EFFECTIVE_SOURCE_MAP_SHA256=mapping['effective_map_sha256'])
        original=batch._effective_predecessor_pin
        namespace=dict(original.__globals__);namespace['release_sources']=source
        comparison=types.FunctionType(original.__code__,namespace,original.__name__,original.__defaults__)
        comparison.__kwdefaults__=original.__kwdefaults__
        entry=next(e for e in mapping['effective_entries'] if
            e['path'].replace('\\','/')=='src/signalforge/runtime/storage_governance_v100.py')
        with self.assertRaisesRegex(RuntimeError,'QUALIFIED_PREDECESSOR_TRANSITION_SCOPE_INVALID'):
            comparison(entry['path'],entry['historical_sha256'],registry_root=self.registry,
                       batch_id=self.scope['batch_id'],max_dates=1)
        write(self.case/'freeze_eligibility_blockers.json',{
            'canonical_owner_decision_consumer':'IMPLEMENTED_READ_ONLY_ACCEPTED_SOURCE_AND_EXCEPTION_RECORDS',
            'new_lineage_authority':'REQUIRES_SEPARATE_ACCEPTED_DECISION; CURRENT_ATTEMPT_IS_CONSUMED',
            'native_predecessor_transition':'HISTORICAL_PIN_SCOPE_REMAINS_OLD_BATCH_ONLY',
            'production_acceptance':'LIVE_PRODUCTION_PROOF_REQUIRED',
            'freeze_eligible':False})

    def test_accepted_human_decision_consumer_and_consumed_attempt_rejection(self):
        source_path=ROOT/'artifacts/current_run/sustain103_v112_source_qualification_v100/owner_source_qualification_v112_v2.json'
        exception_path=ROOT/'artifacts/current_run/sustain103_june27_exceptional_attempt_authorization_v101/exceptional_attempt_owner_decision_v100_corrected.json'
        source=authority.verify_accepted_owner_decision(source_path,'SOURCE_QUALIFICATION')
        exception=authority.verify_accepted_owner_decision(exception_path,'EXCEPTIONAL_ATTEMPT_AUTHORIZATION')
        self.assertEqual(source['physical_sha256'],'2f254a82bc1a8e4e7e2755f124e45e5dbea75e488ca323193ade6f9f03e7f239')
        self.assertEqual(exception['physical_sha256'],'d7e787f8a52b862e7bac784db939a86365ff1a6c58bd6e65433743f29782c3c5')
        self.assertEqual(source['registry_sequence'],78);self.assertFalse(source['historical_payload_verified'])
        self.assertFalse(source['decision']['scope']['production_authority_granted'])
        self.assertFalse(exception['decision']['scope']['execution_authority_granted'])
        self.assertEqual(exception['decision']['scope']['exception_attempt_id'],c.USED_ATTEMPT)
        with self.assertRaisesRegex(RuntimeError,'STALE_REGISTRY_HEAD'):
            authority.verify_accepted_owner_decision(source_path,'SOURCE_QUALIFICATION',expected_head='0'*64)
        with self.assertRaisesRegex(RuntimeError,'OWNER_DECISION_SCHEMA_OR_DIGEST_INVALID'):
            authority.verify_accepted_owner_decision(source_path,'POLICY_ACCEPTANCE')

    def test_fresh_lineage_scope_is_exact_and_old_owner_decision_cannot_be_reused(self):
        source=self.foundation.scope if hasattr(self.foundation,'scope') else self.scope
        source_record=c.read(self.root/'SOURCE_QUALIFICATION.json')
        policy_record=c.read(self.root/'POLICY_ACCEPTANCE.json')
        exception_record=c.read(self.root/'EXCEPTIONAL_ATTEMPT_AUTHORIZATION.json')
        scope=exception_record['scope']
        source_set=c.read(self.root/'SOURCE_QUALIFICATION.json')['scope']['runtime_sources']
        checked,accepted_scope=preflight_adapter._fixture_authority(self.registry,self.root,
            scope['batch_id'],c.digest(source_set))
        self.assertTrue(accepted_scope['fixture_only'])
        self.assertFalse(accepted_scope['production_authority_granted'])
        self.assertEqual(accepted_scope['attempt_id'],self.scope['attempt_id'])
        verified=authority.validate_fresh_lineage_scope(scope,batch_id=scope['batch_id'],
            parent_attempt_ids=[c.OLD_ATTEMPT,c.USED_ATTEMPT],
            source_decision_sha256=source_record['record_sha256'],
            policy_decision_sha256=policy_record['record_sha256'],
            expected_source_set_sha256=c.digest(scope['runtime_sources']),allow_fixture=True)
        self.assertEqual(verified['attempt_id'],self.scope['attempt_id'])
        self.assertTrue(verified['fixture_only'] if 'fixture_only' in verified else True)
        self.assertFalse(verified['production_authority_granted'])
        altered=dict(scope);altered['batch_id']='other-june27-batch'
        with self.assertRaisesRegex(RuntimeError,'FRESH_LINEAGE_SCOPE_(INVALID|MISMATCH)'):
            authority.validate_fresh_lineage_scope(altered,batch_id='other-june27-batch',
                parent_attempt_ids=[c.OLD_ATTEMPT,c.USED_ATTEMPT],
                source_decision_sha256=source_record['record_sha256'],
                policy_decision_sha256=policy_record['record_sha256'],
                expected_source_set_sha256=c.digest(scope['runtime_sources']),allow_fixture=True)
        with self.assertRaisesRegex(RuntimeError,'FRESH_LINEAGE_SCOPE_MISMATCH'):
            authority.validate_fresh_lineage_scope({**scope,'exception_attempt_id':c.USED_ATTEMPT},
                batch_id=scope['batch_id'],parent_attempt_ids=[c.OLD_ATTEMPT,c.USED_ATTEMPT],
                source_decision_sha256=source_record['record_sha256'],
                policy_decision_sha256=policy_record['record_sha256'],
                expected_source_set_sha256=c.digest(scope['runtime_sources']),allow_fixture=True)

    def test_canonical_consumed_exception_cannot_authorize_fresh_lineage(self):
        source_path=ROOT/'artifacts/current_run/sustain103_v112_source_qualification_v100/owner_source_qualification_v112_v2.json'
        exception_path=ROOT/'artifacts/current_run/sustain103_june27_exceptional_attempt_authorization_v101/exceptional_attempt_owner_decision_v100_corrected.json'
        checked=c.legacy_registry(ROOT/'workflow/governance/decision_registry_v100')
        policy_path=ROOT/'artifacts/current_run/sustain103_june27_v107_owner_decisions_v100/accept_exception_policy_owner_decision_v100.json'
        source=c.read(source_path)
        release_manifest=ROOT/source['scope']['evidence_sha256']['release_manifest']['path']
        source_set=c.read(release_manifest)['runtime_sources']
        with self.assertRaisesRegex(RuntimeError,'FRESH_LINEAGE_SCOPE_(INVALID|MISMATCH)'):
            authority.verify_fresh_lineage_decision(exception_decision_path=exception_path,
                source_decision_path=source_path,policy_decision_path=policy_path,
                batch_id=self.scope['batch_id'],parent_attempt_ids=[c.OLD_ATTEMPT,c.USED_ATTEMPT],
                expected_source_set_sha256=c.digest(source_set),
                expected_registry_head=checked['head_sha256'])

    def test_owner_authorization_pair_consumes_both_records_without_fixture_authority(self):
        manifest=batch.load_manifest(self.manifest_path)
        plan=manifest['plan'];permit=plan['permit'];prefix_path=self.case/'prefix.json'
        prefix_result=prefix.verify_prefix_reference(prefix_path,
            source_pins=permit['historical_source_bindings'])
        source_path=ROOT/'artifacts/current_run/sustain103_v112_source_qualification_v100/owner_source_qualification_v112_v2.json'
        source=authority.verify_accepted_owner_decision(source_path,'SOURCE_QUALIFICATION')['decision']['scope']
        release_manifest=ROOT/source['evidence_sha256']['release_manifest']['path']
        runtime_sources=c.read(release_manifest)['runtime_sources']
        release={"release_id":source['release_id'],"release_number":source['release_number'],
            "release_package_sha256":source['release_package_sha256'],
            "effective_source_map_sha256":source['effective_historical_source_map_sha256']}
        source_hashes={
            'accepted_release_package:sustain103-june27-successor-runtime-v112.zip':source['release_package_sha256'],
            'effective_source_map':authority.SOURCE_MAP,
            'tools/workflow/historical_replay/sustain103_june27_one_date_successor_v112.py':
                runtime_sources['tools/workflow/historical_replay/sustain103_june27_one_date_successor_v112.py']}
        common={'scope_class':'LIVE_PRODUCTION_ONLY','artifact_paths':[
                self.manifest_path.relative_to(ROOT).as_posix(),prefix_path.relative_to(ROOT).as_posix()],
            'source_sha256':source_hashes,'evidence':[
                {'path':self.manifest_path.relative_to(ROOT).as_posix(),'sha256':c.sha(self.manifest_path)},
                {'path':prefix_path.relative_to(ROOT).as_posix(),'sha256':c.sha(prefix_path)}],
            'runtime_release':release,'dates':[c.DATE],'max_dates':1,'hard_stop_before':'2023-06-28',
            'plan_sha256':manifest['plan_sha256'],'permit_sha256':batch.digest(permit),
            'permit_descriptor_sha256':batch.digest(permit),'permit_descriptor_expires_epoch':permit['expires_epoch'],
            'permit_descriptor_expires_at_utc':datetime.fromtimestamp(permit['expires_epoch'],timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'prefix_reference_path':str(prefix_path.resolve()),'prefix_reference_sha256':prefix_result['sha256'],
            'prefix_reference_file_sha256':c.sha(prefix_path),'accepted_prefix_count':443,
            'prefix_proof_sha256':authority.PREFIX_PROOF,'source_binding_count':permit['source_binding_count'],
            'source_bindings_sha256':permit['source_bindings_sha256'],'exception_attempt_id':permit['exception_attempt_id'],
            'exceptional_decision_event_sha256':permit['exceptional_decision_event_sha256'],
            'exceptional_owner_decision_sha256':permit['exceptional_owner_decision_sha256'],
            'original_failed_attempt_id':authority.ORIGINAL_ATTEMPT,
            'original_failed_lease_id':permit['original_failed_lease_id'],
            'original_attempt_history':{'attempt_id':authority.ORIGINAL_ATTEMPT,'attempts':1,
                'max_attempts':1,'retry_dates':[],'state':'FAILED_BLOCKED'},
            'registry_sequence':78,'registry_head_sha256':c.BASE_HEAD,'fixture_only':True,
            'phase_journal_activation_authorized':False,'june28_or_later_authorized':False,
            'stage14_authorized':False,'lease_activation_authorized':False,
            'production_authority_granted':False,'live_production_authorized':False,
            'permit_issuance_authorized':False,'permit_descriptor':permit,
            'effective_source_map_sha256':permit['effective_source_map_sha256']}
        permit_path=self.case/'permit_owner_fixture.json';live_path=self.case/'live_owner_fixture.json'
        def save(path,decision_id,decision_type,operation,**extra):
            record={'record_type':'SIGNALFORGE_OWNER_GOVERNANCE_DECISION','record_version':'v100',
                'decision_id':decision_id,'decision_type':decision_type,'decision':'APPROVE',
                'owner':{'full_identity':'Tony Greener','stable_owner_identifier':'Tony Greener',
                    'authority':'System Owner under adopted Single-Owner Charter SHA-256 '+authority.CHARTER,
                    'role':'System Owner under adopted Single-Owner Charter SHA-256 '+authority.CHARTER},
                'decided_at_utc':datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z'),
                'scope':{**copy.deepcopy(common),'operation':operation,**extra},
                'validation':{'commands':['fixture schema validation'],'interpreter':'isolated test'},
                'rationale':'Synthetic isolated test record; not owner approval or production authority.',
                'supersedes_decision_id':None,'record_sha256':None}
            record['record_sha256']=c.digest(record);write(path,record);return record
        save(permit_path,'FIXTURE-PERMIT-'+uuid.uuid4().hex,'PERMIT_ISSUANCE',
             'ISSUE_PREPARED_SUCCESSOR_PERMIT_FOR_JUNE27_CANARY')
        live_scope={'permit_issuance_decision_path':permit_path.relative_to(ROOT).as_posix(),
                    'permit_issuance_decision_sha256':c.sha(permit_path)}
        save(live_path,'FIXTURE-LIVE-'+uuid.uuid4().hex,'LIVE_PRODUCTION_CONTINUATION',
             'RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY',**live_scope)
        result=authority.validate_owner_authorization_pair(permit_path=permit_path,live_path=live_path,
            manifest_path=self.manifest_path,prefix_reference_path=prefix_path,repo=ROOT,
            fixture_root=self.root,allow_fixture=True)
        self.assertEqual(result['decision'],'FIXTURE_OWNER_PAIR_VALIDATED')
        self.assertTrue(result['fixture_only']);self.assertFalse(result['production_authority_granted'])
        with self.assertRaisesRegex(RuntimeError,'OWNER_PAIR_PERMIT_EXPIRED'):
            authority.validate_owner_authorization_pair(permit_path=permit_path,live_path=live_path,
                manifest_path=self.manifest_path,prefix_reference_path=prefix_path,repo=ROOT,
                fixture_root=self.root,allow_fixture=True,now_epoch=permit['expires_epoch'])
        with self.assertRaisesRegex(RuntimeError,'FIXTURE_DECISION_NOT_PRODUCTION_AUTHORITY'):
            authority.validate_owner_authorization_pair(permit_path=permit_path,live_path=live_path,
                manifest_path=self.manifest_path,prefix_reference_path=prefix_path,repo=ROOT)
        damaged=c.read(live_path);damaged['scope']['permit_issuance_decision_sha256']='0'*64
        damaged['record_sha256']=c.digest({**damaged,'record_sha256':None});write(live_path,damaged)
        with self.assertRaisesRegex(RuntimeError,'PERMIT_TO_LIVE_PHYSICAL_BINDING_INVALID'):
            authority.validate_owner_authorization_pair(permit_path=permit_path,live_path=live_path,
                manifest_path=self.manifest_path,prefix_reference_path=prefix_path,repo=ROOT,
                fixture_root=self.root,allow_fixture=True)

    def test_native_preflight_prepare_and_fresh_worker_use_new_fixture_namespace(self):
        batch_id=self.scope['batch_id']
        preflight_path=self.case/'out/batches'/batch_id/'preflight.json'
        prepared_path=None
        case_state_path=Path(self.config['state_root'])/'admission_state_v100.json'
        state_before=c.sha(case_state_path)
        foundation_state_before=c.sha(self.g.state_path)
        old_file=Path(batch.__file__)
        try:
            result=preflight_adapter.run_fixture_preflight(batch_id=batch_id,max_dates=1,
                governance=self.g,registry_path=self.registry,fixture_root=self.root,
                output_path=preflight_path,controller_path=ENTRY)
            self.assertEqual(result['decision'],'FIXTURE_FRESH_NAMESPACE_PREFLIGHT_READY')
            self.assertEqual(result['selected_dates'],[c.DATE])
            self.assertEqual(result['accepted_date_count'],batch.load_manifest(PREPARED)['accepted_date_count'])
            self.assertEqual(result['inherited_prefix_date_count'],443)
            self.assertFalse(result['production_authority_granted'])
            prepared=preflight_adapter.prepare_fixture_successor(preflight_path=preflight_path,
                registry_path=self.registry,storage_state_path=ROOT/c.GAP_PATH,
                fixture_root=self.root,controller_path=ENTRY)
            self.assertEqual(prepared['decision'],'FIXTURE_FRESH_NAMESPACE_PREPARED_NOT_AUTHORIZED')
            self.assertEqual(prepared['selected_dates'],[c.DATE]);self.assertTrue(prepared['reference_only_prefix'])
            prepared_path=Path(prepared['manifest_path']).resolve()
            manifest=batch.load_manifest(prepared_path)
            self.assertEqual(manifest['plan']['dates'],[c.DATE])
            self.assertEqual(manifest['plan']['batch_id'],batch_id)
            self.assertEqual(manifest['plan']['permit']['exception_attempt_id'],self.scope['attempt_id'])
            self.assertEqual(manifest['plan']['permit']['lineage_sequence'],2)
            self.assertFalse(manifest['completed']);self.assertIsNone(manifest['lease'])
            self.assertFalse(manifest['recovery_executed'])
            prefix_path=prepared_path.with_name('accepted_prefix_reference_v110.json')
            ref=prefix.verify_prefix_reference(prefix_path,
                source_pins=manifest['plan']['permit']['historical_source_bindings'])['prefix_reference']
            self.assertEqual(ref['accepted_date_count'],443)
            self.assertFalse(ref['successor_lease_owns_prefix'])
            self.assertFalse(ref['successor_accounting_includes_prefix'])
            # Complete only the existing synthetic fixture authorization pair;
            # these records carry no human or canonical authority.
            permit_path=Path(self.config['permit_record']);live_path=Path(self.config['live_record'])
            permit_record=c.read(permit_path);live_record=c.read(live_path)
            permit=manifest['plan']['permit'];plan=manifest['plan']
            bindings={'dates':[c.DATE],'max_dates':1,'hard_stop_before':'2023-06-28',
                'plan_sha256':manifest['plan_sha256'],'permit_sha256':c.digest(permit),
                'prefix_file_sha256':c.sha(prefix_path),'attempt_id':self.scope['attempt_id']}
            permit_record['scope'].update(bindings,permit_issuance_authorized=True)
            permit_record['record_sha256']=c.digest({**permit_record,'record_sha256':None})
            write(permit_path,permit_record)
            live_record['scope'].update(bindings,simulated_live_continuation_authorized=True,
                permit_issuance_decision_path=str(permit_path.resolve()),
                permit_issuance_decision_sha256=c.sha(permit_path))
            live_record['record_sha256']=c.digest({**live_record,'record_sha256':None})
            write(live_path,live_record)
            self.config['manifest_path']=str(prepared_path)
            self.config['prefix_path']=str(prefix_path)
            self.config_path.write_text(json.dumps(self.config,sort_keys=True),encoding='utf-8')
            run=self.run_cli(mode='after_attach')
            self.assertEqual(run.returncode,1,run.stdout)
            final=batch.load_manifest(prepared_path)
            lease=self.state()['leases'][final['lease']]
            self.assertEqual(final['phase'],'FAILED_BLOCKED')
            self.assertEqual(lease['dates'][c.DATE]['attempts'],1)
            self.assertEqual(len(lease['workers']),1)
            self.assertNotEqual(lease['owner']['pid'],lease['workers'][0]['pid'])
            self.assertIn('REAL_FROZEN_WORKER_REQUIRED',lease['error']['detail'])
            self.assertEqual(lease['accounting'],{});self.assertIsNone(lease['publication'])
            self.assertFalse(final['completed']);self.assertFalse(final['recovery_executed'])
            self.assertFalse(ref['successor_checkpoint_contains_prefix'])
        finally:
            batch.__file__=str(old_file)
        # Preflight and preparation are read-only with respect to fixture state;
        # only the subsequent controller/worker fixture admission mutated it.
        self.assertNotEqual(state_before,c.sha(case_state_path))
        self.assertEqual(foundation_state_before,c.sha(self.g.state_path))


class GenuinePriorEvidenceTests(unittest.TestCase):
    def test_original_immutable_receipt_and_checkpoint_readonly(self):
        proof_path=ROOT/'artifacts/current_run/sustain103_june27_exceptional_attempt_integration_candidate_v100/accepted_prefix_physical_proof_v100.json'
        proof=c.read(proof_path);entry=proof['entries'][0]
        self.assertEqual(entry['date'],'2021-09-08')
        receipt_path=Path(entry['receipt_path']);bundle=Path(entry['bundle_path']);ledger=Path(entry['checkpoint_path'])
        self.assertEqual(c.sha(receipt_path),entry['receipt_sha256'])
        original_receipt=c.read(receipt_path)
        self.assertEqual(original_receipt['receipt_version'],'production_single_pass_v100')
        self.assertFalse(original_receipt['second_replay_executed'])
        state_path=ROOT/c.GAP_PATH
        observed=[state_path,ledger,receipt_path,*[bundle/r['physical_archive'] for r in original_receipt['artifacts'].values()]]
        before={str(p):c.sha(p) for p in observed}
        legacy=c.legacy_registry(ROOT/'workflow/governance/decision_registry_v100')
        mapping=runtime.legacy_source_map(legacy)
        runtime.accepted_certificate_context._QUALIFICATION_CONTEXT.set((mapping,ROOT,ROOT))
        cls=runtime.bind_lifecycle(runtime.certificates.qualification)
        g=DispositionVolumeGovernance(state_path.parent)
        lease=g.snapshot()['leases'][entry['lease_id']]
        selection=batch.base.GovernedRecoveryLifecycle.frozen_selection(entry['date'],lease['permit'])
        life=cls(g,entry['lease_id'],batch.validated.producer(lease['permit']),selection=selection,
                 batch_inventory=lease['permit']['batch_inventory'])
        receipt=life.validate_receipt(bundle,entry['date'])
        self.assertEqual(receipt,original_receipt)
        manifest=batch.load_manifest(Path(entry['batch_manifest_path']))
        controller=batch.BatchController(g,manifest,Path(entry['batch_manifest_path']),lifecycle_factory=cls)
        completed=controller.verify_complete(entry['lease_id'],entry['date'])
        self.assertEqual(completed['receipt_sha256'],entry['receipt_sha256'])
        def forbidden_write(*a,**k):raise AssertionError('READ_ONLY_REGRESSION_WRITE_DENIED')
        life.store.atomic_json=forbidden_write
        cp=life.store.commit_checkpoint(ledger,bundle,life.manifest,entry['date'])
        cp2=life.store.commit_checkpoint(ledger,bundle,life.manifest,entry['date'])
        self.assertEqual(cp,cp2)
        with self.assertRaisesRegex(RuntimeError,'IMMUTABLE_GENERATION_EXISTS'):
            life.publish(bundle,bundle,entry['date'])
        with self.assertRaisesRegex(RuntimeError,'ACCOUNTING_DATE_CONFLICT'):
            g.reconcile_date(entry['lease_id'],date=entry['date'],checkpoint=cp,receipt_sha256=entry['receipt_sha256'])
        self.assertEqual(before,{str(p):c.sha(p) for p in observed})
        out=ROOT/'artifacts/current_run/sustain103_recovery_reconciliation_v100/prior_receipt_readonly_result.json'
        if out.exists():out=out.with_name('prior_receipt_readonly_'+uuid.uuid4().hex[:8]+'.json')
        write(out,{'date':entry['date'],'receipt_path':str(receipt_path),'receipt_sha256':entry['receipt_sha256'],
            'original_lease_id':entry['lease_id'],'receipt_validator':'original corrected immutable-reference method with accepted source/certificate dependency',
            'receipt_validation':'PASS','controller_verify_complete':'PASS','checkpoint_existing_entry_idempotence':'PASS',
            'duplicate_publication':'REJECTED_IMMUTABLE_GENERATION_EXISTS','reaccounting':'REJECTED_ACCOUNTING_DATE_CONFLICT',
            'protected_files_before':before,'protected_files_after':{str(p):c.sha(p) for p in observed},
            'publication_executed':False,'new_accounting_executed':False,'new_checkpoint_executed':False,
            'historical_payload_verified':False,'authority':'original accepted lineage only; no June27 reassignment'})


if __name__=='__main__':unittest.main()
