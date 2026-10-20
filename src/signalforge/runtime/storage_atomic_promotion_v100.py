"""Exact-pair scratch promotion using the accepted volume ledger and native pins.

No rename exemption, overwrite, cross-volume copy, allocation debit, or cleanup.
The durable intent is committed before a no-replace handle-based atomic rename.
"""
from contextlib import ExitStack
import ctypes
from ctypes import wintypes as W
import os
from pathlib import Path

from signalforge.runtime.storage_governance_v100 import (
    NativeFile, RetentionClass, require, digest, valid_sha, safe_path,
    process_identity, _Identity, _Standard,
)


def _rename_pinned(handle, target):
    """FileRenameInfo ReplaceIfExists=False; source handle denies other writers."""
    name='\\\\?\\'+str(target)
    class RenameInfo(ctypes.Structure):
        _fields_=[('ReplaceIfExists',W.BOOLEAN),('RootDirectory',W.HANDLE),
                  ('FileNameLength',W.DWORD),('FileName',W.WCHAR*len(name))]
    info=RenameInfo(False,None,len(name.encode('utf-16-le')),name)
    if not handle.k.SetFileInformationByHandle(handle.h,3,ctypes.byref(info),ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())


def _verify_handle(handle, target, record):
    identity,standard=_Identity(),_Standard()
    require(handle.k.GetFileInformationByHandle(handle.h,ctypes.byref(identity))
            and handle.k.GetFileInformationByHandleEx(handle.h,1,ctypes.byref(standard),ctypes.sizeof(standard)), 'PROMOTION_HANDLE_MEASUREMENT_FAILED')
    require(f'{identity.volume}:{(identity.index_high<<32)|identity.index_low}'==record['file_id']
            and standard.allocation==record['allocated_bytes'] and standard.size==record['logical_bytes']
            and identity.links==1 and not standard.pending and not identity.attributes&0x400,'PROMOTION_CURRENT_NATIVE_IDENTITY_MISMATCH')
    buf=ctypes.create_unicode_buffer(32768)
    n=handle.k.GetFinalPathNameByHandleW(handle.h,buf,len(buf),0)
    require(0<n<len(buf) and os.path.normcase(buf.value.removeprefix('\\\\?\\'))==os.path.normcase(str(target)), 'PROMOTION_FINAL_HANDLE_PATH_MISMATCH')
    require(handle.info['file_id']==record['file_id'] and handle.info['allocated_bytes']==record['allocated_bytes']
            and handle.info['logical_bytes']==record['logical_bytes'] and handle.info['link_count']==1, 'PROMOTION_NATIVE_IDENTITY_MISMATCH')
    require(handle.hash()==record['stored_sha256'],'PROMOTION_CONTENT_CHANGED')


class AtomicScratchPromotion:
    """An explicit caller binds the allowed producer/date/target and exact oracle."""
    def __init__(self, governance, lease):
        self.g,self.lease=governance,lease

    def promote(self, source, target, *, expected_sha256, authorization, inject=lambda stage:None):
        require(valid_sha(expected_sha256),'PROMOTION_ORACLE_REQUIRED')
        source,target=Path(source).absolute(),Path(target).absolute()
        require(source==target.with_suffix(target.suffix+'.tmp') and source.parent==target.parent,'EXACT_TEMPORARY_PAIR_REQUIRED')
        require({'producer_path','producer_sha256','decision_date','target','purpose'}<=set(authorization),'PROMOTION_AUTHORIZATION_INCOMPLETE')
        require(authorization['target']==str(target) and authorization['purpose']=='STAGE05_EXACT_TEMPORARY_PROMOTION'
                and valid_sha(authorization['producer_sha256']),'PROMOTION_TARGET_NOT_AUTHORIZED')
        key=digest({'source':str(source),'target':str(target),'authorization':authorization,'expected_sha256':expected_sha256})
        with ExitStack() as pins:
            with self.g.transaction() as state:
                l=state['leases'][self.lease];root=Path(l['owned_root'])
                require(l['status']=='RUNNING' and l['active_date']==authorization['decision_date'],'PROMOTION_DATE_NOT_RUNNING')
                require(process_identity() in [l['owner'],*l['workers']],'PROMOTION_WRITER_NOT_REGISTERED')
                require(l['permit']['expires_epoch']>__import__('time').time(),'PROMOTION_PERMIT_EXPIRED')
                safe_path(source,root);safe_path(target,root)
                require('.work' in target.relative_to(root).parts,'PROMOTION_SCRATCH_ONLY')
                self.g._capacity(state)
                for parent in (source.parent,*source.parent.parents):
                    pins.enter_context(NativeFile(parent,root,directory=True,pin=True))
                    if parent==root:break
                promotions=l.setdefault('file_promotions',{})
                p=promotions.get(key)
                if p:
                    require(p['authorization']==authorization and p['expected_sha256']==expected_sha256
                        and p['attempt_id']==l['dates'][l['active_date']]['attempt_id']
                        and p['manifest_sha256']==l['permit']['manifest_sha256']
                        and p['permit_sha256']==l['permit_sha256'] and p['policy_sha256']==self.g.policy.sha256,'PROMOTION_INTENT_BINDING_CHANGED')
                    a=l['artifacts'][p['artifact_id']]
                else:
                    require(source.exists() and not target.exists(),'FRESH_PROMOTION_DESTINATION_REQUIRED')
                    candidates=[a for a in l['artifacts'].values() if a['path']==str(source) and not a['deleted']]
                    require(len(candidates)==1 and not any(a['path']==str(target) for a in l['artifacts'].values()),'PROMOTION_REGISTRY_TARGET_CONFLICT')
                    a=candidates[0]
                    require(a['date']==l['active_date'] and a['attempt_id']==l['dates'][l['active_date']]['attempt_id']
                        and a['hash_state']=='SEALED_EXACT' and not a['mutable']
                        and a['storage_class']==RetentionClass.TEMPORARY_EXECUTION_ARTIFACT
                        and a['stored_sha256']==a['raw_sha256']==expected_sha256
                        and a.get('pending_allocation',0)==0,'PROMOTION_SOURCE_NOT_VERIFIED')
                    p={'state':'INTENT','artifact_id':a['artifact_id'],'source':str(source),'target':str(target),
                       'authorization':dict(authorization),'expected_sha256':expected_sha256,
                       'attempt_id':a['attempt_id'],'manifest_sha256':l['permit']['manifest_sha256'],
                       'permit_sha256':l['permit_sha256'],'policy_sha256':self.g.policy.sha256,
                       'file_id':a['file_id'],'logical_bytes':a['logical_bytes'],'allocated_bytes':a['allocated_bytes'],
                       'stored_sha256':a['stored_sha256']}
                    promotions[key]=p
                require(not (source.exists() and target.exists()),'PROMOTION_BOTH_PATHS_EXIST')
                current=source if source.exists() else target
                require(current.exists(),'PROMOTION_BOTH_PATHS_MISSING')
                require((p['state']=='INTENT' and a['path']==str(source)) or
                        (p['state']=='COMPLETE' and a['path']==str(target) and current==target),'PROMOTION_REGISTRY_STATE_CONFLICT')
                h=pins.enter_context(NativeFile(current,root,delete=current==source,pin=True))
                _verify_handle(h,current,p)
                require(h.info['volume_id']==self.g.volume_id,'PROMOTION_CROSS_VOLUME')
                # File already allocated and counted. No destination copy or debit.
                require(a['allocated_bytes']<=a['cap'] and l['allocated_bytes']<=l['peak_cap'],'PROMOTION_ACCOUNTING_CAP')
            # The intent is durable here, before filesystem mutation.
            inject('after_intent')
            with self.g.transaction() as state:
                l=state['leases'][self.lease];p=l['file_promotions'][key];a=l['artifacts'][p['artifact_id']]
                require(l['status']=='RUNNING' and l['active_date']==authorization['decision_date'],'PROMOTION_STOPPED')
                self.g._capacity(state)
                if source.exists():
                    require(not target.exists(),'PROMOTION_DESTINATION_APPEARED')
                    _rename_pinned(h,target)
                    inject('after_rename')
                else:
                    require(target.exists(),'PROMOTION_RESTART_PATH_MISSING')
                _verify_handle(h,target,p)
                require(a['allocated_bytes']==p['allocated_bytes'],'PROMOTION_ALLOCATION_CHANGED')
                a['path']=str(target);a['logical_name']=target.name;a['representation_of']=target.name
                p['state']='COMPLETE';p['verified_target_sha256']=expected_sha256
                p['allocation_delta_bytes']=0
            inject('after_registry_commit')
        return self.g.snapshot()['leases'][self.lease]['file_promotions'][key]
