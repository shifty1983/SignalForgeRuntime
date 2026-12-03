"""The 18 accepted control families. New isolated fixtures only; keep evidence."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
sys.dont_write_bytecode=True
from signalforge.runtime.storage_governance_v100 import (
    VolumeGovernance, StoragePolicy, StorageBlocked, RetentionClass as RC,
    NativeFile, physical_inventory, process_identity, sha, digest, GIB,
)
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import (
    GovernedRecoveryLifecycle, MANIFEST_SHA, CORE_SHA, CALLS_SHA,
)

EVIDENCE=None
OBSERVATIONS=[]
PRODUCER={'path':'synthetic/accepted_producer','version':'v100','sha256':'1'*64,'configuration_sha256':'2'*64}


def permit(policy, *, dates=('2022-06-27',), retained=8*1024**2, date_cap=16*1024**2):
    return {'run_id':uuid.uuid4().hex,'scope':'BOUNDED_BATCH','dates':list(dates),
        'manifest_sha256':MANIFEST_SHA,'call_inputs_sha256':CALLS_SHA,'binding_sha256':'3'*64,
        'policy_sha256':policy.sha256,'retained_cap':retained,'date_caps':{d:date_cap for d in dates},
        'max_attempts':2,'retry_dates':[],'expires_epoch':time.time()+3600,'known_writers':True}


class Controls(unittest.TestCase):
    def setUp(self):
        global EVIDENCE
        # Standalone pytest does not call main() with --evidence-root.
        if EVIDENCE is None:
            EVIDENCE=ROOT/'artifacts/sg527'/('pytest_evidence_'+uuid.uuid4().hex[:12])
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        self.root=ROOT/'artifacts/sg527'/EVIDENCE.name[-2:]/self._testMethodName.removeprefix('test_')[:18]/uuid.uuid4().hex[:8]
        self.root.mkdir(parents=True)
        self.free=[200*GIB]
        self.g=VolumeGovernance(self.root/'volume',free_provider=lambda:self.free[0],fixture_mode=True)
        self.p=permit(self.g.policy)
        self.lease=self.g.admit_batch(self.p,accepted_permit_sha256=digest(self.p),owned_root=self.root/'run',peak_cap=24*1024**2)
        self.date=self.p['dates'][0];self.g.reserve_date(self.lease,self.date)
        self.life=GovernedRecoveryLifecycle(self.g,self.lease,PRODUCER,fixture_mode=True)

    def blocked(self,fn):
        with self.assertRaises((RuntimeError,TypeError,PermissionError,ValueError,KeyError,OSError,AssertionError)):
            fn()

    def raw(self,name='payload.jsonl',data=b'{"candidate_key":"a","horizon_days":5}\r\n',retention=RC.TEMPORARY_EXECUTION_ARTIFACT):
        path=self.life.root/'.work'/self.date/name
        self.g.governed_mkdir(self.lease,path.parent)
        aid=self.life.declare(path,retention=retention)
        with self.g.governed_open(self.lease,aid) as stream:stream.write(data)
        return path,aid

    def prepared(self):
        raw,aid=self.raw()
        staging=self.life.root/'.work'/'staging'
        record,keeper=self.life.archive(raw,staging/'payload.jsonl.zst',1024**2)
        receipt={'decision_date':self.date,'manifest_sha256':MANIFEST_SHA,'storage_policy_sha256':self.g.policy.sha256,
            'required_checks':{k:True for k in ['stage12_exact_parity','stage13_exact_parity','candidate_identity','deterministic_replay','reader_compatibility']},
            'artifacts':{'payload.jsonl':record}}
        self.life.atomic_json(staging/'acceptance_receipt.json',receipt)
        self.g.bind_keeper(self.lease,aid,keeper)
        return raw,aid,keeper,staging,self.life.root/'accepted'/self.date/'generation_1'

    def published(self):
        raw,aid,keeper,staging,accepted=self.prepared()
        checkpoint,accounting=self.life.publish(staging,accepted,self.date)
        return raw,aid,keeper,accepted,checkpoint,accounting

    def release(self,aid):
        a=self.g.artifact(self.lease,aid)
        self.g.record_dependency_release(self.lease,aid,'archive_and_reader_validation',owner=self.p['run_id'],
            evidence_sha256=sha(self.life.ledger),consumed_raw_sha256=a['raw_sha256'])

    def test_capacity_boundary(self):
        policy=self.g.policy
        peak=1024**2
        # Account for existing lease, both stop budgets and fixed metadata overlap.
        required=self.g._required(self.g.snapshot(),extra=peak+policy.stop_budget)
        p=permit(policy,retained=4096,date_cap=8192)
        self.free[0]=required-1
        target=self.root/'denied'
        self.blocked(lambda:self.g.admit_batch(p,accepted_permit_sha256=digest(p),owned_root=target,peak_cap=peak))
        self.assertFalse(target.exists())
        self.free[0]=required
        other=self.g.admit_batch(p,accepted_permit_sha256=digest(p),owned_root=target,peak_cap=peak)
        self.assertIn(other,self.g.snapshot()['leases'])
        self.blocked(lambda:StoragePolicy(hard_floor=69*GIB))
        self.blocked(lambda:StoragePolicy(reserve=4*GIB))
        OBSERVATIONS.append({'test':'capacity_boundary','admission_required_bytes':required,'one_byte_below_rejected':True})

    def test_shared_volume_race(self):
        policy=self.g.policy;peak=GIB
        self.free[0]=self.g._required(self.g.snapshot(),extra=peak+policy.stop_budget)
        def admit(i):
            p=permit(policy,retained=4096,date_cap=8192)
            try:
                return self.g.admit_batch(p,accepted_permit_sha256=digest(p),owned_root=self.root/f'race{i}',peak_cap=peak)
            except StorageBlocked:return None
        with ThreadPoolExecutor(2) as pool:results=list(pool.map(admit,range(2)))
        self.assertEqual(sum(x is not None for x in results),1)
        self.g.attach_worker(self.lease)
        self.blocked(lambda:self.g.attach_worker(self.lease))
        # Different processes update the same state under the native file lock.
        script="import sys;sys.path[:0]=['src'];from signalforge.runtime.storage_governance_v100 import VolumeGovernance;g=VolumeGovernance(sys.argv[1],fixture_mode=True);\nfor i in range(6):\n with g.transaction() as s:s['race_counter']=s.get('race_counter',0)+1"
        children=[subprocess.Popen([sys.executable,'-B','-c',script,str(self.g.root)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
        for child in children:
            out,err=child.communicate(timeout=30);self.assertEqual(child.returncode,0,err.decode(errors='replace'))
        self.assertEqual(self.g.snapshot()['race_counter'],12)

    def test_materialized_reservation(self):
        before=self.g._required(self.g.snapshot())
        raw,aid=self.raw(data=os.urandom(18000))
        allocated=self.g.artifact(self.lease,aid)['allocated_bytes']
        self.assertGreater(allocated,0)
        self.free[0]-=allocated
        after=self.g._required(self.g.snapshot())
        self.assertEqual(before-after,allocated)
        self.assertEqual(self.free[0]-after,200*GIB-before)
        record=self.g.artifact(self.lease,aid)
        self.assertEqual(record['pending_allocation'],0)
        self.g.check_write(self.lease,aid,record['logical_bytes']) if record['mutable'] else self.blocked(lambda:self.g.check_write(self.lease,aid,100))
        with self.g.transaction() as state:
            state['leases'][self.lease]['permit']['phase_caps']={'RAW_REPLAY':4096}
        extra=self.life.declare(self.life.root/'.work'/'phase_overrun')
        self.blocked(lambda:self.g.governed_open(self.lease,extra))

    def test_rolling_growth(self):
        raw,aid,keeper,accepted,cp,account=self.published()
        self.assertGreater(account['actual_retained_bytes'],0)
        measured=physical_inventory([Path(a['path']) for a in self.g.snapshot()['leases'][self.lease]['artifacts'].values() if not a['deleted'] and a['storage_class']==RC.REQUIRED_ACCEPTED_EVIDENCE],self.life.root)
        self.assertEqual(account['actual_retained_bytes'],measured['allocated_bytes'])
        self.release(aid);self.life.cleanup([aid]);self.g.finish_date(self.lease,self.date)
        # A favorable compression observation cannot make insufficient capacity pass.
        self.free[0]=75*GIB
        p=permit(self.g.policy)
        self.blocked(lambda:self.g.admit_batch(p,accepted_permit_sha256=digest(p),owned_root=self.root/'later',peak_cap=24*1024**2))
        OBSERVATIONS.append({'test':'rolling_growth',**account})

    def test_all_writer_paths(self):
        with self.life.io_scope():
            directory=self.life.root/'.work'/'writes';directory.mkdir(parents=True)
            target=directory/'progress_v102.json'
            with target.open('w',encoding='utf-8',newline=None) as w:
                w.writelines(['one\n','two\n']);w.flush()
                self.blocked(lambda:w.truncate(0))
                self.blocked(lambda:os.write(w.fileno(),b'bypass'))
            with target.open('a',encoding='utf-8') as w:w.write('three\n')
            with target.open('w',encoding='utf-8') as w:w.write('new\n')
            shutil=__import__('shutil');shutil.copyfile(target,directory/'copy.json')
            (directory/'worker_result_v100.json').write_text('{}\n',encoding='utf-8')
            self.life.atomic_json(directory/'checkpoint.json',{'generation':1})
            self.blocked(lambda:os.open(directory/'unmetered',os.O_CREAT|os.O_WRONLY))
            self.blocked(lambda:(self.root/'outside.txt').write_text('no',encoding='utf-8'))
            self.blocked(lambda:os.rename(target,directory/'renamed'))
        ids=self.g.snapshot()['leases'][self.lease]['artifacts']
        self.assertTrue(any(a['path'].endswith('worker_result_v100.json') and a['hash_state']=='SEALED_EXACT' for a in ids.values()))
        self.assertFalse((directory/'unmetered').exists())
        with self.g.transaction() as state:state['leases'][self.lease]['permit']['date_caps'][self.date]=4096
        self.blocked(lambda:self.g.governed_mkdir(self.lease,directory/'excessive'/'nested'/'workspace'))
        self.assertFalse((directory/'excessive').exists())

    def test_serialization_identity(self):
        text='{"candidate_key":"caf\u00e9","horizon_days":5}\n'
        ordinary=self.root/'plain';ordinary.write_text(text,encoding='utf-8',newline=None)
        hashes=[]
        for i in range(2):
            path=self.life.root/'.work'/f'replay{i}.jsonl'
            self.g.governed_mkdir(self.lease,path.parent)
            aid=self.life.declare(path)
            with self.g.governed_open(self.lease,aid,'w',encoding='utf-8',newline=None) as w:w.write(text)
            self.assertEqual(path.read_bytes(),ordinary.read_bytes());hashes.append(sha(path))
        self.assertEqual(*hashes)
        OBSERVATIONS.append({'test':'serialization_identity','replay_1_sha256':hashes[0],'replay_2_sha256':hashes[1]})

    def test_compress_incompressible_empty(self):
        for name,data in [('empty',b''),('entropy',os.urandom(8192))]:
            path,aid=self.raw(name,data)
            target=self.life.root/'.work'/(name+'.zst')
            rec,k=self.life.archive(path,target,32768)
            self.assertEqual(self.life.store.decoded_digest(target,len(data)),(sha(path),len(data)))
            decoded,decoded_id=self.life.decode_verified_record(target.parent,name,rec,self.life.root/'.work'/'decoded'/name)
            self.assertEqual(decoded.read_bytes(),data)
            if not data:self.assertGreater(rec['stored_bytes'],0)
        raw,aid=self.raw('over',os.urandom(8192))
        self.blocked(lambda:self.life.archive(raw,self.life.root/'.work'/'over.zst',1))
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['dates'][self.date]['state'],'FAILED_BLOCKED')
        # Writer stop is not acceptance/completion; caller must stop the batch.
        self.g.mark_failed(self.lease,'ARTIFACT_CAP_EXCEEDED')
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['status'],'FAILED_BLOCKED')

    def test_reader_equivalence(self):
        import zstandard as zstd
        from signalforge.runtime.historical_replay.stage14_binding_core_v100 import bind_candidate_rows
        from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import _iter_rows
        base=ROOT/'artifacts/current_run/522_validate_lossless_full_chain_storage_amendment_v100/validation_accepted'
        proof=[]
        frozen={r['decision_date']:r for r in [json.loads(line) for line in (ROOT/'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100/frozen_reconstruction_call_inputs_v100.jsonl').read_text(encoding='utf-8').splitlines()]}
        for date in ['2021-08-12','2025-08-15']:
            bundle=base/date;receipt=json.loads((bundle/'acceptance_receipt.json').read_text(encoding='utf-8'))
            records=receipt['artifacts'];raw_shas={}
            for logical in ['valuation_stage08_12.jsonl','pareto_dispositions.jsonl']:
                a=records[logical];stored=bundle/a['physical_archive']
                self.assertEqual(sha(stored),a['stored_sha256'])
                raw_shas[logical]=self.life.store.decoded_digest(stored,a['raw_bytes'])[0]
                self.assertEqual(raw_shas[logical],a['raw_sha256'])
                oracle='expected_stage12_sha256' if logical.startswith('valuation') else 'expected_stage13_sha256'
                self.assertEqual(raw_shas[logical],frozen[date]['historical_manifest_record'][oracle])
            def rows(logical):
                with (bundle/records[logical]['physical_archive']).open('rb') as f,zstd.ZstdDecompressor().stream_reader(f) as reader,io.TextIOWrapper(reader,encoding='utf-8-sig') as text:
                    for line in text:
                        if line.strip():yield json.loads(line)
            pareto=next(r for r in rows('pareto_dispositions.jsonl') if r['pareto_disposition']=='RETAINED')
            construction=next(r for r in rows('construction.jsonl') if r['candidate_key']==pareto['candidate_key'])
            original,counters=bind_candidate_rows([pareto],{construction['candidate_key']:construction},date)
            self.assertFalse(any(counters.values()))
            path,aid=self.raw(date+'.jsonl',(json.dumps(pareto,sort_keys=True)+'\r\n').encode())
            rec,k=self.life.archive(path,self.life.root/'.work'/(date+'.zst'),1024**2)
            decoded=self.life.root/'.work'/(date+'decoded.jsonl')
            self.g.governed_mkdir(self.lease,decoded.parent)
            decoded_id=self.life.declare(decoded)
            # Explicit decode using the same original codec; no Stage14 orchestrator.
            with self.g.governed_open(self.lease,decoded_id) as w:
                w.write(zstd.ZstdDecompressor().decompress(Path(self.g.artifact(self.lease,k)['path']).read_bytes(),max_output_size=rec['raw_bytes']))
            actual=list(_iter_rows(decoded))
            bound,counters2=bind_candidate_rows(actual,{construction['candidate_key']:construction},date)
            self.assertEqual((bound,counters2),(original,counters));self.assertEqual(sha(path),sha(decoded))
            proof.append({'date':date,'historical_raw_hashes_verified':raw_shas,'stage14_pure_reader_equal':True,'row_count':len(bound)})
        OBSERVATIONS.append({'test':'reader_equivalence','groups_and_dates':proof,'stage14_orchestrator_executed':False})
        raw,aid,k,accepted,cp,account=self.published()
        destination=self.life.root/'.work'/'consumer'/'payload.jsonl'
        resolved,resolved_id=self.life.materialize(accepted,'payload.jsonl',destination,self.date)
        self.assertEqual(resolved.read_bytes(),raw.read_bytes())
        self.assertEqual(self.g.artifact(self.lease,resolved_id)['phase_role'],'DECODED')

    def test_publication_crashes(self):
        for point in ['before_receipt','after_receipt','after_rename','after_checkpoint','before_accounting','after_accounting']:
            # New namespace for each injected crash; old fixtures retained.
            g=VolumeGovernance(self.root/point/'volume',fixture_mode=True)
            p=permit(g.policy);lease=g.admit_batch(p,accepted_permit_sha256=digest(p),owned_root=self.root/point/'run',peak_cap=24*1024**2)
            g.reserve_date(lease,self.date);life=GovernedRecoveryLifecycle(g,lease,PRODUCER,fixture_mode=True)
            old=(self.g,self.p,self.lease,self.life);self.g,self.p,self.lease,self.life=g,p,lease,life
            raw,aid,k,staging,accepted=self.prepared()
            def crash(stage):
                if stage==point:raise RuntimeError('injected '+point)
            with self.assertRaises(RuntimeError):life.publish(staging,accepted,self.date,inject=crash)
            self.assertTrue(raw.exists())
            if point in ('before_receipt','after_receipt'):
                self.assertFalse(life.ledger.exists());self.blocked(lambda:life.cleanup([aid]))
            else:
                cp,account=life.resume_publication(self.date)
                first=life.ledger.read_bytes();cp2,a2=life.resume_publication(self.date)
                self.assertEqual(first,life.ledger.read_bytes());self.assertEqual(cp,cp2)
                self.assertTrue(account['actual_retained_bytes']>=0)
            self.g,self.p,self.lease,self.life=old

    def test_restart_identity(self):
        identity=process_identity()
        self.blocked(lambda:self.g.resume_reconcile(self.lease,owner_identity=dict(identity,start=identity['start']+1),manifest_sha256=MANIFEST_SHA,policy_sha256=self.g.policy.sha256))
        self.blocked(lambda:self.g.resume_reconcile(self.lease,owner_identity=identity,manifest_sha256='0'*64,policy_sha256=self.g.policy.sha256))
        self.blocked(lambda:self.g.resume_reconcile(self.lease,owner_identity=identity,manifest_sha256=MANIFEST_SHA,policy_sha256='0'*64))
        resumed=self.g.resume_reconcile(self.lease,owner_identity=identity,manifest_sha256=MANIFEST_SHA,policy_sha256=self.g.policy.sha256)
        self.assertEqual(resumed['owner'],identity)
        old_identity=dict(identity,start=identity['start']-1)
        with self.g.transaction() as state:state['leases'][self.lease]['owner']=old_identity
        self.blocked(lambda:self.g.resume_reconcile(self.lease,owner_identity=old_identity,manifest_sha256=MANIFEST_SHA,policy_sha256=self.g.policy.sha256))
        with self.g.transaction() as state:state['leases'][self.lease]['owner']=identity
        raw,aid,k,accepted,cp,account=self.published()
        self.life.resume_publication(self.date)
        self.assertEqual(cp['generation'],json.loads(self.life.ledger.read_text(encoding='utf-8'))['generation'])
        original=self.g.state_path.read_bytes();self.g.state_path.write_bytes(original[:-3])
        self.blocked(lambda:self.g.snapshot())

    def test_cleanup_dependencies(self):
        raw,aid,k,accepted,cp,account=self.published()
        self.blocked(lambda:self.life.cleanup([aid]));self.assertTrue(raw.exists())
        self.blocked(lambda:self.life.cleanup([k]))
        pending=self.life.declare(self.life.root/'.work'/'pending_unwritten')
        self.blocked(lambda:self.life.cleanup([pending]))
        # An uncreated declaration is not a physical file and must be reconciled
        # explicitly; remove only this synthetic declaration to continue control.
        with self.g.transaction() as state:del state['leases'][self.lease]['artifacts'][pending]
        a=self.g.artifact(self.lease,aid)
        self.blocked(lambda:self.g.record_dependency_release(self.lease,aid,'archive_and_reader_validation',owner='wrong_owner',evidence_sha256='a'*64,consumed_raw_sha256=a['raw_sha256']))
        self.release(aid)
        keeper=Path(self.g.artifact(self.lease,k)['path']);body=keeper.read_bytes();keeper.write_bytes(b'bad')
        self.blocked(lambda:self.life.cleanup([aid]));self.assertTrue(raw.exists());keeper.write_bytes(body)
        records,account=self.life.cleanup([aid]);self.assertFalse(raw.exists());self.assertTrue(keeper.exists())
        self.assertEqual([r['event'] for r in records],['INTENT','COMMIT'])
        self.blocked(lambda:self.g.declare_artifact(self.lease,self.life.root/'unknown',storage_class='unknown',producer=PRODUCER,owner='owner',cap=1024))
        self.blocked(lambda:self.g.declare_artifact(self.lease,self.life.root/'immutable',storage_class=RC.IMMUTABLE_AUTHORITY,producer=PRODUCER,owner='owner',cap=1024))

    def test_cleanup_interruptions(self):
        raw,aid,k,accepted,cp,account=self.published();self.release(aid)
        def crash(stage):
            if stage=='after_delete':raise RuntimeError('power loss after delete')
        with self.assertRaises(RuntimeError):self.life.cleanup([aid],inject=crash)
        self.assertFalse(raw.exists())
        records,account=self.life.cleanup([aid]);self.assertEqual([r['event'] for r in records],['INTENT','COMMIT'])
        records2,account2=self.life.cleanup([aid]);self.assertEqual(records,records2)
        raw.parent.mkdir(exist_ok=True);raw.write_bytes(b'reappeared')
        self.blocked(lambda:self.life.cleanup([aid]))
        # Preserve a torn final segment and adopt no bogus completion record.
        from signalforge.runtime.storage_governance_v100 import CleanupJournal
        journal=self.g.root/('cleanup_'+self.lease)
        with (journal/'cleanup_9999.jsonl').open('ab') as f:f.write(b'{"torn":')
        row=self.g.artifact(self.lease,aid);parsed=CleanupJournal(journal,[row])
        self.assertEqual(len(parsed.records),2)

    def test_path_identity(self):
        raw,aid=self.raw(data=os.urandom(8192))
        link=raw.with_name('hardlink');os.link(raw,link)
        self.blocked(lambda:self.g.governed_open(self.lease,aid,'ab'))
        inv=physical_inventory([raw,link],self.life.root)
        self.assertEqual(inv['unique_file_count'],1)
        self.assertEqual(inv['allocated_bytes'],self.g.artifact(self.lease,aid)['allocated_bytes'])
        target=self.root/'junction_target';target.mkdir()
        junction=self.life.root/'junction'
        self.assertTrue(target.resolve().is_relative_to(self.root.resolve()))
        command=subprocess.run(['cmd','/c','mklink','/J',str(junction),str(target)],capture_output=True,timeout=20)
        self.assertEqual(command.returncode,0,command.stderr.decode(errors='replace'))
        self.blocked(lambda:self.life.declare(junction/'escape.json'))
        self.blocked(lambda:self.life.declare(self.root/'outside.json'))
        # Whole-directory cleanup is not an API; only artifact IDs are accepted.
        self.blocked(lambda:self.life.cleanup([str(raw.parent)]))
        swapped=raw.with_name('replacement');swapped.write_bytes(b'different content')
        os.replace(swapped,raw)
        self.blocked(lambda:self.g.governed_open(self.lease,aid,'ab'))

    def test_generation_lock(self):
        initial=self.g.snapshot()['generation']
        def update(_):
            with self.g.transaction() as state:state['counter']=state.get('counter',0)+1
        with ThreadPoolExecutor(4) as pool:list(pool.map(update,range(20)))
        snapshot=self.g.snapshot();self.assertEqual(snapshot['counter'],20);self.assertEqual(snapshot['generation'],initial+20)
        raw,aid,k,accepted,cp,account=self.published()
        self.release(aid)
        with self.g.transaction() as state:state['leases'][self.lease]['ledger_generation']+=1
        self.blocked(lambda:self.life.cleanup([aid]));self.assertTrue(raw.exists())

    def test_floor_external_pressure(self):
        raw,aid=self.raw()
        path=self.life.root/'.work'/'pressure';pid=self.life.declare(path)
        self.free[0]=75*GIB+8192
        self.blocked(lambda:self.g.governed_open(self.lease,pid))
        self.assertFalse(path.exists())
        stop=self.g.safe_stop(self.lease,'EXTERNAL_VOLUME_PRESSURE')
        self.assertTrue(stop.exists());self.assertTrue(raw.exists())
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['status'],'FAILED_BLOCKED')
        self.free[0]=75*GIB-1
        self.blocked(lambda:self.g.safe_stop(self.lease,'NO_FLOOR_CAPACITY'))

    def test_failure_retry_caps(self):
        raw,aid=self.raw()
        self.g.mark_failed(self.lease,'injected failure')
        self.blocked(lambda:self.g.reserve_date(self.lease,self.date))
        self.blocked(lambda:self.g.reserve_date(self.lease,self.date,retry=True))
        self.assertTrue(raw.exists())
        # A changed permit digest cannot be substituted on an existing lease.
        changed=dict(self.p,retry_dates=[self.date])
        self.blocked(lambda:self.g.admit_batch(changed,accepted_permit_sha256=digest(self.p),owned_root=self.root/'retry',peak_cap=24*1024**2))
        # Explicit retry originally bound into its permit, with finite attempt limit.
        p=permit(self.g.policy);p['retry_dates']=[self.date]
        lease=self.g.admit_batch(p,accepted_permit_sha256=digest(p),owned_root=self.root/'permitted_retry',peak_cap=24*1024**2)
        first=self.g.reserve_date(lease,self.date);self.g.mark_failed(lease,'failed')
        second=self.g.reserve_date(lease,self.date,retry=True);self.assertNotEqual(first,second)
        self.g.mark_failed(lease,'failed twice');self.blocked(lambda:self.g.reserve_date(lease,self.date,retry=True))

    def test_permit_scope(self):
        self.blocked(lambda:self.g.reserve_date(self.lease,'2026-08-21'))
        p=dict(self.p,run_id=uuid.uuid4().hex,scope='WHOLE_HISTORY')
        self.blocked(lambda:self.g.admit_batch(p,accepted_permit_sha256=digest(p),owned_root=self.root/'allhistory',peak_cap=24*1024**2))
        self.blocked(lambda:GovernedRecoveryLifecycle.frozen_selection('2021-08-03',dict(self.p,manifest_sha256='0'*64)))
        self.blocked(lambda:self.g.close_lease(self.lease))
        self.assertFalse(hasattr(self.g,'authorize_whole_history'))
        reuse=json.loads((ROOT/'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100/accepted_stage13_reuse_inventory_v100.json').read_text(encoding='utf-8'))
        self.assertEqual(len(reuse),14)
        for row in reuse:self.assertEqual(sha(ROOT/row['stage13_path']),row['stage13_sha256'])

    def test_protected_immutability(self):
        baseline=json.loads((ROOT/'artifacts/current_run/526_design_minimum_enforceable_storage_governance_v100/source_baseline.json').read_text(encoding='utf-8'))
        for name,row in baseline.items():self.assertEqual(sha(ROOT/name),row['sha256'],name)
        authority=self.root/'protected_authority.json';authority.write_bytes(b'immutable input')
        original=sha(authority)
        with self.life.io_scope():
            self.blocked(lambda:authority.write_bytes(b'overwrite'))
            self.blocked(lambda:authority.unlink())
            self.blocked(lambda:subprocess.run([sys.executable,'-c','print(1)']))
        self.assertEqual(sha(authority),original)
        import ast
        source=ast.parse((ROOT/'src/signalforge/runtime/storage_governance_v100.py').read_text(encoding='utf-8'))
        self.assertFalse(any(isinstance(n,ast.ImportFrom) and n.module and any(x in n.module for x in ['expectancy','ranking','valuation','portfolio']) for n in ast.walk(source)))


def main():
    global EVIDENCE
    parser=argparse.ArgumentParser();parser.add_argument('--evidence-root',required=True);args=parser.parse_args()
    EVIDENCE=Path(args.evidence_root).absolute()
    EVIDENCE.mkdir(parents=True,exist_ok=True)
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Controls)
    class Result(unittest.TextTestResult):
        def __init__(self,*args):super().__init__(*args);self.records=[]
        def addSuccess(self,test):super().addSuccess(test);self.records.append({'test_id':test._testMethodName.removeprefix('test_'),'status':'PASS'})
        def addError(self,test,err):super().addError(test,err);self.records.append({'test_id':test._testMethodName.removeprefix('test_'),'status':'ERROR','detail':self._exc_info_to_string(err,test)})
        def addFailure(self,test,err):super().addFailure(test,err);self.records.append({'test_id':test._testMethodName.removeprefix('test_'),'status':'FAIL','detail':self._exc_info_to_string(err,test)})
    result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(suite)
    evidence={'tests_run':result.testsRun,'passed':sum(r['status']=='PASS' for r in result.records),'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'tests':result.records,'observations':OBSERVATIONS,'fixture_root':str(ROOT/'artifacts/sg527'/EVIDENCE.name[-2:]),'existing_artifacts_deleted':False,'historical_reconstruction_executed':False,'stage14_orchestrator_executed':False}
    (EVIDENCE/'acceptance_test_results.json').write_text(json.dumps(evidence,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__=='__main__':main()
