from __future__ import annotations

from contextlib import contextmanager, ExitStack, redirect_stdout
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from tools.workflow.historical_replay import renew_sustained_active_lease_permit_v100 as r
from tools.workflow.historical_replay import sustain103_failed_attempt_disposition_v100 as prior
from tools.workflow.historical_replay import sustain103_worker_path_parent_disposition_v100 as recovery
from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103


class Fixture:
    def __init__(self):
        self.root = ROOT / '.isolated' / ('p_' + uuid.uuid4().hex[:12])
        self.root.mkdir(parents=True)
        state_root = self.root / 'state'
        state_root.mkdir()
        out = self.root / 'out'
        parent_path = out / 'continuations/sustain103/run_manifest.json'
        batch_path = out / 'batches/sustain103_0054/batch_manifest.json'
        owned = self.root / 'owned'
        ledger_path = owned / 'recovery_ledger_v100.json'
        bundle = owned / 'accepted/2023-05-30/accepted-attempt'
        bundle.mkdir(parents=True)
        receipt = bundle / 'acceptance_receipt.json'
        receipt.write_text('{"accepted_fixture":true}', encoding='utf-8')
        accepted_sha = r.file_sha(receipt)
        (self.root / 'source.py').write_text('fixture_source = 1\n', encoding='utf-8')
        pins = {'source.py': r.file_sha(self.root / 'source.py')}
        now = int(time.time())
        permit = {'run_id': 'capacity_capped_v100_sustain103_0054', 'expires_epoch': now - 100,
                  'dates': ['2023-05-26', '2023-05-30', '2023-05-31'],
                  'max_attempts': 1, 'retry_dates': [],
                  'controller_sha256': r.file_sha(Path(v103.__file__))}
        bp = {'source_pins': pins, 'permit': permit, 'permit_sha256': r.digest(permit),
              'dates': permit['dates'], 'whole_history_authorized': False}
        pp = {'source_pins': pins}
        parent_sha = r.digest(pp)
        self.parent = {'phase': 'FAILED_BLOCKED', 'plan': pp, 'plan_sha256': parent_sha,
            'active_batch': str(batch_path), 'completed': {},
            'blockers': [{'classification': 'RenewalBlocked', 'detail':
                'RENEWED_WORKER_FAILED:1:TypeError:argument should be a str or an os.PathLike NoneType'}]}
        self.batch = {'phase': 'RUNNING', 'plan': bp, 'plan_sha256': r.digest(bp),
            'active_date': prior.DATE, 'lease': r.LEASE_ID, 'selected_dates': permit['dates'],
            'whole_history_authorized': False,
            'completed': {r.ACTIVE_DATE: {'receipt_sha256': accepted_sha}}}
        self.lease = {'status': 'RUNNING', 'active_date': prior.DATE, 'run_id': permit['run_id'],
            'permit': permit, 'permit_sha256': r.digest(permit), 'ledger_generation': 2,
            'owner': {'pid': 2147483647, 'start': 1}, 'workers': [], 'owned_root': str(owned),
            'dates': {prior.DATE: {'state': 'RUNNING', 'attempts': 1, 'attempt_id': prior.ATTEMPT_ID},
                      r.ACTIVE_DATE: {'state': 'COMPLETE_ACCEPTED', 'attempts': 1, 'attempt_id': r.ATTEMPT_ID}},
            'artifacts': {}, 'directory_claims': {}, 'publication': None,
            'accounting': {r.ACTIVE_DATE: {'receipt_sha256': accepted_sha, 'checkpoint_generation': 2}}}
        self.ledger = {'generation': 2, 'dates': {r.ACTIVE_DATE: {'state': 'COMPLETE_ACCEPTED',
            'receipt_sha256': accepted_sha, 'bundle': str(bundle)}}}
        old_parent = copy.deepcopy(self.parent)
        old_parent['blockers'] = [{'classification': 'RenewalBlocked', 'detail': 'CONTROLLER_STILL_OWNED'}]
        old_batch = copy.deepcopy(self.batch); old_batch['phase'] = 'FAILED_BLOCKED'
        old_lease = copy.deepcopy(self.lease); old_lease['status'] = 'FAILED_BLOCKED'
        old_lease['owner'] = {'pid': 99, 'start': 1}
        stop = {'status': 'FAILED_BLOCKED', 'run_id': permit['run_id'], 'owner': old_lease['owner'],
                'reason': {'detail': 'CONTROLLER_STILL_OWNED'}}
        stop_path = state_root / 'original_stop.json'; self.write(stop_path, stop)
        previous = {'format': prior.FORMAT, 'lease_id': r.LEASE_ID, 'plan_sha256': parent_sha,
            'attempt_id': prior.ATTEMPT_ID, 'date': prior.DATE,
            'failed_lease_sha256': r.digest(old_lease),
            'original_parent': old_parent, 'original_batch': old_batch, 'original_lease': old_lease,
            'reservation_resumed_without_new_attempt': True, 'attempt_limit_changed': False,
            'stop_record_sha256': r.file_sha(stop_path)}
        previous['disposition_id'] = r.digest({k: previous[k] for k in
            ('format', 'lease_id', 'plan_sha256', 'attempt_id', 'failed_lease_sha256')})
        prev_env = prior.make_envelope(previous)
        self.lease['recovery_history'] = [{'event': 'UNSTARTED_ATTEMPT_DISPOSITIONED',
            'date': prior.DATE, 'attempt_id': prior.ATTEMPT_ID, 'receipt_sha256': prev_env['sha256']}]
        renewal = {'format': r.FORMAT, 'adapter_sha256': r.file_sha(Path(r.__file__)),
            'parent_plan_sha256': parent_sha, 'batch_plan_sha256': self.batch['plan_sha256'],
            'parent_source_bindings_sha256': r.digest(pins), 'batch_source_bindings_sha256': r.digest(pins),
            'original_permit_sha256': r.digest(permit), 'original_permit_expires_epoch': permit['expires_epoch'],
            'lease_id': r.LEASE_ID, 'run_id': permit['run_id'], 'owned_root': str(owned),
            'authorized_dates': ['2023-05-30', '2023-05-31'], 'active_date': r.ACTIVE_DATE,
            'attempt_id': r.ATTEMPT_ID, 'checkpoint_generation': 2, 'accepted_receipt_sha256': accepted_sha,
            'renewed_expires_epoch': now + 3600, 'authorization': 'EXPLICIT_OPERATOR_RENEWAL',
            'authorized_by': 'operator'}
        renewal['renewal_id'] = r.digest(renewal)
        renewal_dir = state_root / 'permit_renewals'
        self.renewal_path = renewal_dir / ('sustain103_' + r.LEASE_ID + '.json')
        self.renewal_env = r.envelope(renewal); self.write(self.renewal_path, self.renewal_env)
        self.paths = {'ROOT': self.root, 'PARENT_MANIFEST': parent_path, 'BATCH_MANIFEST': batch_path,
            'STATE_ROOT': state_root, 'STATE_FILE': state_root / 'admission_state_v100.json',
            'LEDGER': ledger_path, 'RENEWAL_DIR': renewal_dir}
        self.previous_dir = state_root / 'failed_continuation_dispositions'
        self.previous_path = self.previous_dir / f'sustain103_{r.LEASE_ID}_{prior.ATTEMPT_ID}.json'
        self.write(self.previous_path, prev_env)
        self.write(parent_path, {'manifest': self.parent, 'sha256': r.digest(self.parent)})
        self.write(batch_path, {'manifest': self.batch, 'sha256': r.digest(self.batch)})
        self.write(ledger_path, self.ledger)
        self.state = {'generation': 1, 'leases': {r.LEASE_ID: self.lease}}
        self.write(self.paths['STATE_FILE'], {'state': self.state, 'sha256': r.digest(self.state)})
        self.config = {'root': str(self.root), 'r_paths': {k: str(v) for k,v in self.paths.items()},
            'parent_plan_sha': parent_sha, 'accepted_receipt_sha': accepted_sha}
        self.config_path = self.root / 'fixture.json'; self.write(self.config_path, self.config)
        self.patches = ExitStack()
        self.patches.enter_context(patch.multiple(r, **self.paths,
            PARENT_PLAN_SHA=parent_sha, EXPECTED_RECEIPT=accepted_sha))
        self.patches.enter_context(patch.multiple(prior, ROOT=self.root, PARENT_PLAN_SHA=parent_sha,
            STOP_PATH=stop_path, DISPOSITION_DIR=self.previous_dir))
        self.patches.enter_context(patch.multiple(recovery, ROOT=self.root,
            FAILED_PARENT_SHA=r.digest(self.parent), BATCH_SHA=r.digest(self.batch),
            LEASE_SHA=r.digest(self.lease), LEDGER_SHA=r.digest(self.ledger),
            PREVIOUS_SHA=prev_env['sha256'], STOP_SHA=r.file_sha(stop_path),
            RENEWAL_SHA=self.renewal_env['sha256'], SOURCE_COUNT=1))
        self.free = 200 * 1024**3

    @staticmethod
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(r.canonical(value), encoding='utf-8')

    @contextmanager
    def transaction(self):
        yield self.state

    def _free(self): return self.free
    def _required(self, state): return 100 * 1024**3

    def run(self, *, inject=lambda _: None, identity=lambda pid: None):
        with v103.continuation.single_operator(r.PARENT_MANIFEST):
            return recovery.execute_locked(self, 'operator', process_identity=identity, inject=inject)

    def close(self): self.patches.close()


class ParentDispositionTests(unittest.TestCase):
    def setUp(self):
        self.f = Fixture(); self.addCleanup(self.f.close)
        self.protected = {str(p): r.file_sha(p) for p in
            (r.BATCH_MANIFEST, r.STATE_FILE, r.LEDGER, prior.STOP_PATH, self.f.previous_path, self.f.renewal_path)}

    def assert_preserved(self):
        self.assertEqual(self.protected, {p:r.file_sha(Path(p)) for p in self.protected})
        self.assertEqual(self.f.lease['dates'][prior.DATE]['attempts'], 1)
        self.assertFalse((Path(self.f.lease['owned_root'])/'.work'/prior.DATE).exists())

    def test_parent_only_disposition_and_idempotence(self):
        result = self.f.run()
        self.assertEqual(recovery.read_envelope(r.PARENT_MANIFEST)['phase'], 'RUNNING')
        sha = r.file_sha(r.PARENT_MANIFEST)
        self.assertEqual(self.f.run(), result)
        self.assertEqual(r.file_sha(r.PARENT_MANIFEST), sha)
        self.assert_preserved()

    def test_authorized_cli_path_and_repeated_command(self):
        args=['--apply','--authorize-parent-disposition','--authorized-by','operator',
              '--parent-plan-sha256',r.PARENT_PLAN_SHA,'--lease',r.LEASE_ID,
              '--attempt-id',prior.ATTEMPT_ID,'--failed-parent-sha256',recovery.FAILED_PARENT_SHA]
        with patch.object(v103.batch,'state_governance',return_value=self.f), \
             patch.object(r,'write_terminal',lambda result:None), redirect_stdout(io.StringIO()):
            self.assertEqual(recovery.main(args),0)
            self.assertEqual(recovery.main(args),0)
        self.assert_preserved()

    def test_disposition_direct_script_help_imports(self):
        result=subprocess.run([str(ROOT/'.venv/Scripts/python.exe'),'-B',str(Path(recovery.__file__)),'--help'],
            cwd=ROOT,capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('--authorize-parent-disposition',result.stdout)

    def test_all_interruption_boundaries(self):
        for phase in ('after_durable_receipt_temp','after_receipt','before_parent',
                      'after_parent_stage','after_parent_replace'):
            with self.subTest(phase=phase):
                fixture = Fixture()
                try:
                    before_state = copy.deepcopy(fixture.state)
                    def interrupt(stage):
                        if stage == phase: raise RuntimeError('fixture interruption')
                    with self.assertRaisesRegex(RuntimeError, 'fixture interruption'):
                        fixture.run(inject=interrupt)
                    self.assertEqual(fixture.state, before_state)
                    self.assertTrue(fixture.run()['is_ready'])
                    parent = recovery.read_envelope(r.PARENT_MANIFEST)
                    self.assertEqual(sum(e['event']==recovery.EVENT for e in parent['recovery_history']), 1)
                finally: fixture.close()

    def test_unauthorized_wrong_identity_and_plan(self):
        args = dict(authorized=True,authorized_by='operator',plan_sha256=r.PARENT_PLAN_SHA,
            lease_id=r.LEASE_ID,attempt_id=prior.ATTEMPT_ID,failed_parent_sha=recovery.FAILED_PARENT_SHA)
        for key,value in [('authorized',False),('lease_id','wrong'),('plan_sha256','0'*64),
                          ('attempt_id','wrong'),('failed_parent_sha','0'*64),('authorized_by','')]:
            with self.subTest(key=key), self.assertRaises(r.RenewalBlocked):
                recovery.apply_live(**{**args,key:value})
        self.assertFalse(recovery.receipt_path().exists()); self.assert_preserved()

    def test_live_and_reused_owner_rejected(self):
        for start in (1, 2):
            with self.assertRaisesRegex(r.RenewalBlocked,'FAILED_OWNER_STILL_ACTIVE'):
                self.f.run(identity=lambda pid: {'pid':pid,'start':start})
        self.assertFalse(recovery.receipt_path().exists()); self.assert_preserved()

    def test_concurrent_operator_rejected(self):
        args = dict(authorized=True,authorized_by='operator',plan_sha256=r.PARENT_PLAN_SHA,
            lease_id=r.LEASE_ID,attempt_id=prior.ATTEMPT_ID,failed_parent_sha=recovery.FAILED_PARENT_SHA)
        with v103.continuation.single_operator(r.PARENT_MANIFEST):
            with patch.object(v103.batch,'state_governance',return_value=self.f):
                with self.assertRaises(OSError): recovery.apply_live(**args)
        self.assertFalse(recovery.receipt_path().exists())

    def test_source_change_rejected(self):
        (self.f.root/'source.py').write_text('changed',encoding='utf-8')
        with self.assertRaisesRegex(r.RenewalBlocked,'SOURCE_BINDING_CHANGED'): self.f.run()
        self.assertFalse(recovery.receipt_path().exists()); self.assert_preserved()

    def test_capacity_denial(self):
        self.f.free=0
        with self.assertRaisesRegex(r.RenewalBlocked,'CURRENT_CAPACITY_DENIED'): self.f.run()
        self.assertFalse(recovery.receipt_path().exists())

    def test_corrupt_receipt_and_protected_evidence(self):
        self.f.run(inject=lambda stage: None)
        path=recovery.receipt_path(); value=r.read_json(path); value['sha256']='0'*64
        self.f.write(path,value)
        with self.assertRaisesRegex(r.RenewalBlocked,'PARENT_DISPOSITION_CORRUPT'): self.f.run()
        self.assert_preserved()

    def test_preserved_stop_corruption_blocks_interrupted_retry(self):
        def interrupt(stage):
            if stage=='after_receipt': raise RuntimeError('pause')
        with self.assertRaises(RuntimeError): self.f.run(inject=interrupt)
        prior.STOP_PATH.write_text('{}',encoding='utf-8')
        with self.assertRaisesRegex(r.RenewalBlocked,'PROTECTED_DISPOSITION_EVIDENCE_CHANGED'):
            self.f.run()
        self.assertEqual(recovery.read_envelope(r.PARENT_MANIFEST)['phase'],'FAILED_BLOCKED')

    def test_unknown_parent_mutation_and_conflicting_authorizer_rejected(self):
        self.f.run()
        with v103.continuation.single_operator(r.PARENT_MANIFEST):
            with self.assertRaisesRegex(r.RenewalBlocked,'DISPOSITION_AUTHORIZER_CONFLICT'):
                recovery.execute_locked(self.f,'another-operator',process_identity=lambda pid:None)
        p=recovery.read_envelope(r.PARENT_MANIFEST); p['blockers']=[{'new_failure':True}]
        self.f.write(r.PARENT_MANIFEST,{'manifest':p,'sha256':r.digest(p)})
        with self.assertRaisesRegex(r.RenewalBlocked,'PARENT_CHANGED_DURING_DISPOSITION'): self.f.run()
        self.assert_preserved()

    def test_expired_and_corrupt_renewal(self):
        body=copy.deepcopy(self.f.renewal_env['renewal'])
        body['renewed_expires_epoch']=int(time.time())-1; body.pop('renewal_id'); body['renewal_id']=r.digest(body)
        env=r.envelope(body); self.f.write(self.f.renewal_path,env)
        with patch.object(recovery,'RENEWAL_SHA',env['sha256']):
            with self.assertRaisesRegex(r.RenewalBlocked,'RENEWAL_EXPIRED'): self.f.run()
        env['sha256']='0'*64; self.f.write(self.f.renewal_path,env)
        with self.assertRaisesRegex(r.RenewalBlocked,'RENEWAL_ENVELOPE_CORRUPT'): self.f.run()
        self.assertFalse(recovery.receipt_path().exists())

    def test_output_worker_attempt_policy_and_checkpoint_rejected(self):
        mutations=[lambda l:l['workers'].append({'pid':1}),
            lambda l:l['artifacts'].update({'x':{'date':prior.DATE}}),
            lambda l:l.update(publication={'date':prior.DATE}),
            lambda l:l['accounting'].update({prior.DATE:{}}),
            lambda l:l['dates'][prior.DATE].update(attempts=2),
            lambda l:l['permit'].update(max_attempts=2)]
        for mutate in mutations:
            old=copy.deepcopy(self.f.lease); mutate(self.f.lease)
            try:
                with self.assertRaises(r.RenewalBlocked): self.f.run()
                self.assertFalse(recovery.receipt_path().exists())
            finally: self.f.lease.clear(); self.f.lease.update(old)
        self.f.ledger['dates'][prior.DATE]={'state':'COMPLETE_ACCEPTED'}
        self.f.write(r.LEDGER,self.f.ledger)
        with self.assertRaisesRegex(r.RenewalBlocked,'ACCEPTED_CHECKPOINT_CHANGED'): self.f.run()

    def test_scratch_blocks_initial_and_interrupted_retry(self):
        def interrupt(stage):
            if stage=='after_receipt': raise RuntimeError('pause')
        with self.assertRaises(RuntimeError): self.f.run(inject=interrupt)
        (Path(self.f.lease['owned_root'])/'.work'/prior.DATE).mkdir(parents=True)
        with self.assertRaisesRegex(r.RenewalBlocked,'MAY31_SCRATCH_OR_OUTPUT_PRESENT'): self.f.run()
        self.assertEqual(recovery.read_envelope(r.PARENT_MANIFEST)['phase'],'FAILED_BLOCKED')

    def test_invalid_batch_fails_before_ownership_reconciliation(self):
        class Governance:
            policy=type('Policy',(),{'sha256':'policy'})()
            def resume_reconcile(self,*args,**kwargs):
                raise AssertionError('ownership mutation must not occur')
        for value in (None,self.f.root/'other_batch.json'):
            controller=type('Controller',(),{'g':Governance(),'path':value})()
            with self.assertRaises(r.RenewalBlocked):
                r.start_dispositioned_unstarted_worker(controller,self.f.lease,
                    lease_id=r.LEASE_ID,resume=True,worker_runner=lambda *args: self.fail('worker started'),
                    manifest_sha256='manifest')
        self.assert_preserved()


class RenewedSubprocessTests(unittest.TestCase):
    def setUp(self):
        self.f=Fixture(); self.addCleanup(self.f.close)
        self.f.parent['phase']='RUNNING'; self.f.parent['blockers']=[]
        self.f.write(r.PARENT_MANIFEST,{'manifest':self.f.parent,'sha256':r.digest(self.f.parent)})
        self.driver=ROOT/'tests/sustain103_renewed_chain_fixture_v100.py'

    def arguments(self,worker=False):
        args=['--fixture',str(self.f.config_path)]
        if worker: args+=['--worker','--date',prior.DATE,'--batch',str(r.BATCH_MANIFEST)]
        else: args+=['--resume-renewed','--authorize-sustained','--run',str(r.PARENT_MANIFEST),
                     '--plan-sha256',r.PARENT_PLAN_SHA,'--batch',str(r.BATCH_MANIFEST)]
        return args+['--lease',r.LEASE_ID,'--renewal',str(self.f.renewal_path),
                     '--renewal-sha256',self.f.renewal_env['sha256']]

    def invoke(self,args,powershell=False):
        command=[str(ROOT/'.venv/Scripts/python.exe'),'-B',str(self.driver)]+args
        if powershell:
            quote=lambda x: "'"+str(x).replace("'","''")+"'"
            text='& '+' '.join(quote(x) for x in command)+'; exit $LASTEXITCODE'
            command=['powershell','-NoProfile','-NonInteractive','-Command',text]
        return subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=45)

    def test_powershell_resume_launcher_child_and_real_v103_worker_gates(self):
        result=self.invoke(self.arguments(),powershell=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        worker=r.read_json(self.f.root/'worker_boundary.json')
        command=r.read_json(self.f.root/'launcher_argv.json')
        self.assertEqual(command[command.index('--batch')+1],str(r.BATCH_MANIFEST.resolve()))
        self.assertEqual(worker['batch'],str(r.BATCH_MANIFEST.resolve()))
        self.assertTrue(worker['original_worker_gate_reached'])
        self.assertFalse(worker['historical_reconstruction_executed'])

    def test_original_resume_arguments_without_batch_forward_the_canonical_manifest(self):
        args=self.arguments(); i=args.index('--batch'); del args[i:i+2]
        result=self.invoke(args)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(r.read_json(self.f.root/'worker_boundary.json')['batch'],str(r.BATCH_MANIFEST.resolve()))

    def test_missing_incorrect_and_absent_worker_batch_rejected_before_ownership(self):
        for variant in ('missing','wrong','absent'):
            args=self.arguments(worker=True); i=args.index('--batch')
            if variant=='missing': del args[i:i+2]
            elif variant=='wrong': args[i+1]=str(self.f.root/'other_batch.json')
            else: r.BATCH_MANIFEST.rename(r.BATCH_MANIFEST.with_suffix('.saved'))
            before=r.file_sha(r.STATE_FILE)
            result=self.invoke(args)
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            self.assertIn('BATCH_MANIFEST',result.stdout)
            self.assertEqual(r.file_sha(r.STATE_FILE),before)
            self.assertFalse((self.f.root/'worker_boundary.json').exists())

    def test_wrong_resume_batch_and_mismatched_manifest_rejected(self):
        args=self.arguments(); args[args.index('--batch')+1]=str(self.f.root/'wrong.json')
        before=r.file_sha(r.STATE_FILE); result=self.invoke(args)
        self.assertEqual(result.returncode,1,result.stdout+result.stderr)
        self.assertEqual(r.file_sha(r.STATE_FILE),before)
        self.f.batch['lease']='wrong'
        self.f.write(r.BATCH_MANIFEST,{'manifest':self.f.batch,'sha256':r.digest(self.f.batch)})
        result=self.invoke(self.arguments())
        self.assertEqual(result.returncode,1,result.stdout+result.stderr)
        self.assertIn('RENEWAL_BATCH_STATE_CHANGED',result.stdout)
        self.assertEqual(r.file_sha(r.STATE_FILE),before)

    def test_direct_script_bootstrap_no_pythonpath(self):
        env=os.environ.copy(); env.pop('PYTHONPATH',None)
        result=subprocess.run([str(ROOT/'.venv/Scripts/python.exe'),'-B',str(Path(r.__file__)),'--help'],
            cwd=ROOT,env=env,capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr); self.assertIn('--batch',result.stdout)


if __name__=='__main__': unittest.main()
