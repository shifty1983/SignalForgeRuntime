"""Stage-owned exact promotions and resumable metadata; no engine changes."""
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import threading
import time
import uuid

from signalforge.runtime.storage_governance_v100 import (
    require, sha, digest, safe_path, process_identity, NativeFile, internal_io,
    durable_replace, RetentionClass as RC, _INTERNAL_IO,
)
from signalforge.runtime.storage_atomic_promotion_v101 import AtomicScratchPromotion
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import GovernedRecoveryLifecycle, ROOT

SNAP = ROOT/'artifacts/current_run/514_audit_stage02_to_stage13_missing_historical_producer_binding_evidence_v100/source_snapshots'
STAGE05 = ROOT/'src/signalforge/runtime/historical_replay/single_date_opportunity_adapter_v100.py'
STAGE05_SHA = 'e79e199868f03cbd299a44d56778e31618e9a1fb6939e703df62aab59bf89e87'
CONSTRUCTION = {
    'a1d9394cce90270834385f9c2826b1dee14a55500a5ff6bfbafbc261ac259bb4': (SNAP/'construction_a1d9394cce90.py',325),
    '2b20b5915136c30f66485a62d4f7b140f56d0b46d87c403ed016e033c1049bfd': (SNAP/'construction_2b20b5915136.py',331),
    'cacd69c9fbf39deb71a7f89bb9213f6e2d1904707edc9244344945ad2fb2e0f2': (SNAP/'construction_cacd69c9fbf3.py',358),
}
BASE = ROOT/'tools/workflow/historical_replay/storage_governed_recovery_lifecycle_v100.py'
BASE_SHA = '18a0b3b8c6b89fed0b0af7043f700abd7e84a4ed85cd37441cb646f18f18ba70'
NATIVE = ROOT/'src/signalforge/runtime/storage_atomic_promotion_v100.py'
NATIVE_SHA = '76a2a1c5e421fd2288ae07e605c3f5c1731caebb6def506c42ed639016c358e9'


class StageOwnedPublicationLifecycle(GovernedRecoveryLifecycle):
    def __init__(self,*args,**kwargs):
        require(sha(BASE)==BASE_SHA and sha(NATIVE)==NATIVE_SHA,'PUBLICATION_PREDECESSOR_CHANGED')
        super().__init__(*args,**kwargs)
        self.atomic_promotion=AtomicScratchPromotion(self.g,self.lease)

    def publication_binding(self,stage,target):
        l=self.g.snapshot()['leases'][self.lease];date=l['active_date']
        require(l['status']=='RUNNING' and self.selection and self.selection['decision_date']==date,'PUBLICATION_FROZEN_SELECTION_REQUIRED')
        if not self.fixture:
            require(self.frozen_selection(date,l['permit'])==self.selection,'PUBLICATION_SELECTION_CHANGED')
        attempt=l['dates'][date]['attempt_id']
        if stage=='Stage05':
            name='opportunity.jsonl';producer=STAGE05;producer_sha=STAGE05_SHA;line=259
            expected=self.selection['metadata']['05_OPPORTUNITY.COMPLETE.json']['output']['sha256']
        else:
            require(stage=='Stage06','UNBOUND_PUBLICATION_STAGE')
            name='construction.jsonl';producer_sha=self.selection['binding']['stage06_source_sha256']
            require(producer_sha in CONSTRUCTION,'UNBOUND_CONSTRUCTION_PRODUCER')
            producer,line=CONSTRUCTION[producer_sha]
            metadata=self.selection['metadata']['06_CONSTRUCTION.COMPLETE.json']
            require(metadata['implementation_hash']==producer_sha,'CONSTRUCTION_METADATA_OWNER_CONFLICT')
            expected=metadata['output_sha256']
        target=Path(target).absolute()
        allowed={self.root/'.work'/date/attempt/f'replay_{n}'/date/name for n in (1,2)}
        require(target in allowed,'TARGET_NOT_IN_STAGE_OWNED_REPLAY_BOUNDARY')
        safe_path(target,self.root)
        require(sha(producer)==producer_sha,'PUBLICATION_PRODUCER_CHANGED')
        auth={'producer_path':str(producer),'producer_sha256':producer_sha,'decision_date':date,
              'target':str(target),'purpose':stage.upper()+'_EXACT_TEMPORARY_PROMOTION',
              'owning_stage':stage,'historical_path':self.selection['metadata'][
                  '05_OPPORTUNITY.COMPLETE.json' if stage=='Stage05' else '06_CONSTRUCTION.COMPLETE.json'].get('output_path',
                  self.selection['metadata']['05_OPPORTUNITY.COMPLETE.json']['output']['path'])}
        return expected,auth,line

    def promote_producer(self,stage,source,target,*,inject=lambda phase:None):
        expected,auth,_=self.publication_binding(stage,target)
        return self.atomic_promotion.promote(source,target,expected_sha256=expected,authorization=auth,inject=inject)

    @contextmanager
    def io_scope(self):
        owner=threading.get_ident();original=Path.replace
        with super().io_scope():
            def replace(source,target):
                if _INTERNAL_IO.get():return original(source,target)
                require(threading.get_ident()==owner,'UNKNOWN_PUBLICATION_THREAD')
                target=Path(target).absolute()
                stage={'opportunity.jsonl':'Stage05','construction.jsonl':'Stage06'}.get(target.name)
                require(stage is not None,'UNBOUND_PUBLICATION_TARGET')
                _,auth,line=self.publication_binding(stage,target)
                frame=sys._getframe(1)
                require(Path(frame.f_code.co_filename).absolute()==Path(auth['producer_path'])
                        and frame.f_lineno==line,'CROSS_STAGE_OR_UNKNOWN_PUBLICATION_CALLER')
                self.promote_producer(stage,source,target)
                return target
            Path.replace=replace
            try:yield
            finally:Path.replace=original

    def atomic_json(self,path,value,*,inject=lambda phase:None):
        """Existing metadata replacement with durable intent and exact resume proof.

        Restrict this API to the immutable acceptance receipt and mutable run ledger.
        No scratch gets deleted. Old metadata allocation is debited only after the
        intended target's native identity and content are proven.
        """
        path=Path(path).absolute();safe_path(path,self.root)
        l=self.g.snapshot()['leases'][self.lease];date=l['active_date']
        require(date is not None and l['status']=='RUNNING','METADATA_DATE_NOT_RUNNING')
        require(process_identity() in [l['owner'],*l['workers']],'METADATA_WRITER_NOT_REGISTERED')
        require(l['permit']['expires_epoch']>time.time(),'METADATA_PERMIT_EXPIRED')
        receipt=self.root/'.work'/date/('publish_'+l['dates'][date]['attempt_id'])/'acceptance_receipt.json'
        require(path in (self.ledger,receipt),'UNBOUND_METADATA_TARGET')
        if path==self.ledger:
            for d,entry in value['dates'].items():
                r=json.loads((Path(entry['bundle'])/'acceptance_receipt.json').read_text(encoding='utf-8'))
                entry['storage_policy_sha256']=self.g.policy.sha256
                entry['storage_inventory_sha256']=digest(r.get('storage_artifacts',{}))
        payload=json.dumps(value,sort_keys=True,indent=2)+'\n'
        payload_sha=__import__('hashlib').sha256(payload.encode('utf-8')).hexdigest()
        key=str(path)
        pending=l.get('metadata_publications',{}).get(key)
        if pending and pending['state']=='INTENT':
            require(pending['stored_sha256']==payload_sha,'METADATA_RESUME_PAYLOAD_CHANGED')
            intent=pending
        elif pending and pending['state']=='COMPLETE' and pending['stored_sha256']==payload_sha:
            with self.g.transaction() as state:self.g._capacity(state)
            self._metadata_target_proof(pending,path)
            return path
        else:
            self.g.governed_mkdir(self.lease,path.parent)
            temp=path.with_name(path.name+'.tmp.'+uuid.uuid4().hex)
            aid=self.declare(temp,retention=RC.REQUIRED_ACCEPTED_EVIDENCE,phase_role='EVIDENCE')
            with self.g.governed_open(self.lease,aid,'w',encoding='utf-8',newline='\n') as stream:stream.write(payload)
            with self.g.transaction() as state:
                l=state['leases'][self.lease];a=l['artifacts'][aid]
                self.g._capacity(state)
                old=next((x for x in l['artifacts'].values() if x['path']==str(path) and not x['deleted']),None)
                if path.exists():
                    require(path==self.ledger and old and old['mutable'],'IMMUTABLE_METADATA_OVERWRITE_DENIED')
                    self._metadata_target_proof(old,path)
                else:require(old is None,'METADATA_REGISTRY_PATH_MISSING')
                require(a['hash_state']=='SEALED_EXACT' and a['stored_sha256']==payload_sha,'METADATA_SOURCE_UNVERIFIED')
                intent={k:a[k] for k in ('file_id','allocated_bytes','logical_bytes','stored_sha256','attempt_id')}
                intent.update(state='INTENT',source=str(temp),target=str(path),artifact_id=aid,
                              old=dict(old) if old else None,permit_sha256=l['permit_sha256'],
                              policy_sha256=self.g.policy.sha256,manifest_sha256=l['permit']['manifest_sha256'])
                l.setdefault('metadata_publications',{})[key]=intent
            inject('after_metadata_intent')
        with self.g.transaction() as state:
            l=state['leases'][self.lease];p=l['metadata_publications'][key]
            require(l['status']=='RUNNING' and l['active_date']==date,'METADATA_PUBLICATION_STOPPED')
            require(p['permit_sha256']==l['permit_sha256'] and p['policy_sha256']==self.g.policy.sha256
                    and p['manifest_sha256']==l['permit']['manifest_sha256']
                    and p['attempt_id']==l['dates'][date]['attempt_id'],'METADATA_INTENT_BINDING_CHANGED')
            self.g._capacity(state);temp=Path(p['source']);a=l['artifacts'][p['artifact_id']]
            safe_path(temp,self.root);safe_path(path,self.root)
            if temp.exists():
                self._metadata_target_proof(p,temp)
                if p['old']:self._metadata_target_proof(p['old'],path)
                else:require(not path.exists(),'METADATA_DESTINATION_APPEARED')
                with internal_io():durable_replace(temp,path)
                inject('after_metadata_rename')
            self._metadata_target_proof(p,path)
            require(not temp.exists(),'METADATA_SOURCE_REAPPEARED')
            if p['old']:
                old=l['artifacts'][p['old']['artifact_id']]
                require(not old['deleted'] and old==p['old'],'METADATA_OLD_REGISTRY_CHANGED')
                old['deleted']=True;old['replacement_reason']='ATOMIC_METADATA_GENERATION'
                l['allocated_bytes']-=old['allocated_bytes']
            a['path']=str(path);a['mutable']=path==self.ledger;p['state']='COMPLETE'
        inject('after_metadata_registry_commit')
        return path

    def _metadata_target_proof(self,record,path):
        with NativeFile(path,self.root) as h:
            require(h.info['file_id']==record['file_id'] and h.info['allocated_bytes']==record['allocated_bytes']
                    and h.info['logical_bytes']==record['logical_bytes'] and h.info['link_count']==1
                    and h.hash()==record['stored_sha256'],'METADATA_NATIVE_IDENTITY_OR_CONTENT_CHANGED')
