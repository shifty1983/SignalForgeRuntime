"""Additive governed I/O around the accepted recovery/codec functions.

No bulk entrypoint. A later hash-bound finite permit/canary must call this API.
Original reconstruction, codec, Pareto and prospective readers stay unchanged.
"""
from __future__ import annotations
import builtins
from contextlib import contextmanager
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import uuid

from signalforge.runtime.storage_governance_v100 import (
    _INTERNAL_IO, StorageBlocked, RetentionClass as RC, internal_io,
    require, sha, digest, safe_path, NativeFile, release_verified_scratch,
    durable_replace,
)

ROOT = Path(__file__).resolve().parents[3]
STORE = ROOT/'tools/workflow/historical_replay/lossless_full_chain_storage_v100.py'
STORE_SHA = '94054ca576f7dba4f900a2ea6f6de59a855a1c4b238533b883b14646eff621af'
CORE = ROOT/'tools/workflow/historical_replay/execute_bounded_stage02_to_stage13_recovery_canary_v102.py'
CORE_SHA = 'd9227c5dfe8d9397837c6cbe76150d1ebcffe8b8f6ce8a4ea24e9b88cd108a66'
DESIGN = ROOT/'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
MANIFEST_SHA = '4f0ad1185ac659e45e7648fec7887101dde68b4045a2af8cb49624e234732f8c'
CALLS_SHA = '27828b49873ac8ce35f269bfd20f38a0eeacf7d4c991df8e78973793b7ddf7d1'
FULL_CHAIN = {'state_original_validation_result.json','forecast.jsonl','opportunity.jsonl','construction.jsonl',
              'construction_result.json','surface_valuation_eligible.jsonl','surface_non_valuatable.jsonl',
              'corrected_forecast.jsonl','surface_for_valuation.jsonl','multiplier_authority_slice.jsonl',
              'valuation_stage08_12.jsonl','valuation_result.json','pareto_dispositions.jsonl',
              'pareto_result.json','date_result_v102.json'}
_ACTIVE = None


def load_bound(path, expected, name):
    require(sha(path) == expected, 'BOUND_SOURCE_SHA_CHANGED')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _audit(event, args):
    if _ACTIVE is None or _INTERNAL_IO.get():
        return
    if event.startswith('socket.') or event in ('subprocess.Popen','os.system','os.remove','os.rmdir','os.rename','os.link','os.symlink','os.chmod','os.utime','os.mkdir'):
        raise StorageBlocked('UNMETERED_OR_PROHIBITED_OPERATION:'+event)
    if event == 'open':
        _, mode, flags = args
        if (mode and any(c in mode for c in 'wax+')) or (flags and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)):
            raise StorageBlocked('UNMETERED_OPEN_DENIED')


sys.addaudithook(_audit)


class _FlushToken:
    def __init__(self, writer):
        self.writer = writer


class _Facade:
    def __init__(self, writer):
        self._writer = writer
        self.encoding = writer.encoding
    def write(self, value): return self._writer.write(value)
    def writelines(self, lines): return self._writer.writelines(lines)
    def flush(self): return self._writer.flush()
    def close(self): return self._writer.close()
    def fileno(self): return _FlushToken(self._writer)  # no int/index, cannot os.write
    def truncate(self, *args): return self._writer.truncate(*args)
    def __enter__(self): return self
    def __exit__(self, *args): return self._writer.__exit__(*args)


class GovernedRecoveryLifecycle:
    def __init__(self, governance, lease, producer, *, fixture_mode=False, selection=None):
        require(fixture_mode == governance.fixture_mode, 'FIXTURE_MODE_MISMATCH')
        self.g, self.lease, self.producer, self.fixture = governance, lease, producer, fixture_mode
        self.selection = selection
        self.store = load_bound(STORE, STORE_SHA, '_governed_lossless_'+uuid.uuid4().hex)
        self.store.atomic_json = self.atomic_json
        self.store.check_space = self.check_space
        self.root = Path(self.g.snapshot()['leases'][lease]['owned_root'])
        if not fixture_mode:
            require(self.root.is_relative_to(ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100'), 'RECOVERY_NAMESPACE_REQUIRED')
            require(producer['sha256']==CORE_SHA and producer['configuration_sha256']==self.g.snapshot()['leases'][lease]['permit']['binding_sha256'],'PRODUCER_CONFIGURATION_DECLARATION_MISMATCH')
        self.ledger = self.root/'recovery_ledger_v100.json'

    def check_space(self, path, incoming=0, free_override=None):
        require(free_override is None, 'RUNTIME_FREE_OVERRIDE_DENIED')
        with self.g.transaction() as state:
            self.g._capacity(state)
        safe_path(path,self.root,allow_root=True)

    def declare(self, path, *, retention=RC.TEMPORARY_EXECUTION_ARTIFACT, cap=None, mutable=False, phase_role='RAW_REPLAY'):
        path=Path(path).absolute()
        try:
            return self.g.find_artifact(self.lease,path)
        except StorageBlocked:
            l=self.g.snapshot()['leases'][self.lease]
            return self.g.declare_artifact(self.lease,path,storage_class=retention,producer=self.producer,
                owner=l['run_id'],cap=cap or min(l['permit']['date_caps'][l['active_date']],l['peak_cap']),
                consumers=('archive_and_reader_validation',) if retention!=RC.REQUIRED_ACCEPTED_EVIDENCE else (),
                mutable=mutable,phase_role=phase_role)

    @contextmanager
    def io_scope(self):
        """Constrain all producer writes while preserving original text serialization."""
        global _ACTIVE
        require(_ACTIVE is None, 'NESTED_OR_CONCURRENT_IO_SCOPE')
        original_open, original_io, original_mkdir = builtins.open, io.open, Path.mkdir
        original_copy, original_fsync = shutil.copyfile, os.fsync
        owner_thread=threading.get_ident()
        halted=threading.Event();finished=threading.Event()
        def opened(function):
            def wrapped(file, mode='r', *args, **kwargs):
                if _INTERNAL_IO.get() or not any(c in mode for c in 'wax+'):
                    return function(file,mode,*args,**kwargs)
                require(threading.get_ident()==owner_thread and not isinstance(file,int), 'UNKNOWN_WRITER_THREAD_OR_DESCRIPTOR')
                require(not halted.is_set(),'STORAGE_MONITOR_STOPPED_WRITER')
                names=('buffering','encoding','errors','newline','closefd','opener')
                require(len(args)<=len(names) and set(kwargs)<=set(names), 'UNSUPPORTED_WRITE_OPTIONS')
                options=dict(zip(names,args))
                require(not set(options).intersection(kwargs), 'DUPLICATE_WRITE_OPTIONS')
                options.update(kwargs)
                require(options.get('buffering',-1)==-1 and options.get('errors') in (None,'strict') and options.get('closefd',True) and options.get('opener') is None,'UNSUPPORTED_WRITE_OPTIONS')
                keywords={k:v for k,v in options.items() if k in ('encoding','newline')}
                role='EVIDENCE' if Path(file).suffix=='.json' or Path(file).name=='execution_journal_v102.jsonl' else 'RAW_REPLAY'
                aid=self.declare(file,mutable=Path(file).name in ('progress_v102.json','execution_journal_v102.jsonl'),phase_role=role)
                return _Facade(self.g.governed_open(self.lease,aid,mode,**keywords))
            return wrapped
        def mkdir(path, mode=0o777, parents=False, exist_ok=False):
            if _INTERNAL_IO.get():return original_mkdir(path,mode=mode,parents=parents,exist_ok=exist_ok)
            require(threading.get_ident()==owner_thread, 'UNKNOWN_WRITER_THREAD')
            if Path(path).exists():
                safe_path(path,self.root,allow_root=True)
                if not exist_ok:raise FileExistsError(str(path))
                return None
            return self.g.governed_mkdir(self.lease,path)
        def copy(source,target,*,follow_symlinks=True):
            if _INTERNAL_IO.get():return original_copy(source,target,follow_symlinks=follow_symlinks)
            require(follow_symlinks and Path(source).resolve()!=Path(target).resolve(), 'COPY_ALIAS_DENIED')
            with original_open(source,'rb') as src, io.open(target,'wb') as dst:
                for chunk in iter(lambda:src.read(256*1024),b''):dst.write(chunk)
            return target
        def fsync(fd):
            if isinstance(fd,_FlushToken):return fd.writer.flush()
            require(_INTERNAL_IO.get(), 'UNMETERED_DESCRIPTOR_FSYNC')
            return original_fsync(fd)
        _ACTIVE=self
        builtins.open,io.open,Path.mkdir,shutil.copyfile,os.fsync=opened(original_open),opened(original_io),mkdir,copy,fsync
        def monitor():
            while not finished.wait(1):
                try:
                    with self.g.transaction() as state:self.g._capacity(state)
                except Exception:
                    halted.set()
                    try:self.g.safe_stop(self.lease,'STORAGE_MONITOR_CAPACITY_OR_ACCOUNTING_FAILURE')
                    except Exception:pass  # last durable ledger remains; never spend floor
                    return
        watcher=threading.Thread(target=monitor,name='bounded-storage-watch',daemon=True)
        watcher.start()
        try:
            yield
            require(not halted.is_set(),'STORAGE_MONITOR_STOPPED_WORKER')
        except BaseException as error:
            try:self.g.safe_stop(self.lease,{'classification':type(error).__name__,'detail':str(error)[:1024]})
            except Exception:pass  # preserve last durable checkpoint if metadata cannot fit
            raise
        finally:
            finished.set();watcher.join(timeout=2)
            builtins.open,io.open,Path.mkdir,shutil.copyfile,os.fsync=original_open,original_io,original_mkdir,original_copy,original_fsync
            _ACTIVE=None
            require(not watcher.is_alive(),'STORAGE_MONITOR_NOT_JOINED')

    def atomic_json(self,path,value):
        path=Path(path).absolute()
        if path==self.ledger:
            for date,entry in value['dates'].items():
                receipt=json.loads((Path(entry['bundle'])/'acceptance_receipt.json').read_text(encoding='utf-8'))
                entry['storage_policy_sha256']=self.g.policy.sha256
                entry['storage_inventory_sha256']=digest(receipt.get('storage_artifacts',{}))
        self.g.governed_mkdir(self.lease,path.parent)
        temp=path.with_name(path.name+'.tmp.'+uuid.uuid4().hex)
        aid=self.declare(temp,retention=RC.REQUIRED_ACCEPTED_EVIDENCE,phase_role='EVIDENCE')
        with self.g.governed_open(self.lease,aid,'w',encoding='utf-8',newline='\n') as stream:
            stream.write(json.dumps(value,sort_keys=True,indent=2)+'\n')
        with self.g.transaction() as state:
            l=state['leases'][self.lease];a=l['artifacts'][aid]
            self.g._capacity(state)
            safe_path(path,self.root)
            old=next((x for x in l['artifacts'].values() if x['path']==str(path) and not x['deleted']),None)
            if path.exists():
                require(old and old['mutable'], 'IMMUTABLE_METADATA_OVERWRITE_DENIED')
                with NativeFile(path,self.root) as h:
                    require(h.info['file_id']==old['file_id'] and h.info['link_count']==1, 'METADATA_IDENTITY_MISMATCH')
            with internal_io():
                # os.replace shares the same filesystem boundary; file data fsynced.
                durable_replace(temp,path)
            if old:
                old['deleted']=True;old['replacement_reason']='ATOMIC_METADATA_GENERATION'
                l['allocated_bytes']-=old['allocated_bytes']
            a['path']=str(path);a['mutable']=path==self.ledger or path.name.startswith('progress')
        return path

    def archive(self,source,target,cap):
        self.g.governed_mkdir(self.lease,Path(target).parent)
        aid=self.declare(target,retention=RC.REQUIRED_ACCEPTED_EVIDENCE,cap=cap,phase_role='ARCHIVE_STAGING')
        with self.io_scope():
            record=self.store.archive(source,target,sha(source),cap)
        self.g.seal_artifact(self.lease,aid,raw_sha256=record['raw_sha256'],raw_bytes=record['raw_bytes'],codec='zstd')
        return record,aid

    def materialize(self,bundle,logical,destination,date):
        record=self.store.verify_bundle(bundle,self.manifest,date)['artifacts'][logical]
        self.g.governed_mkdir(self.lease,Path(destination).parent)
        aid=self.declare(destination,cap=max(1,record['raw_bytes']+4096),phase_role='DECODED')
        with self.io_scope():
            result=self.store.materialize(bundle,logical,destination,self.manifest,date)
        self.g.seal_artifact(self.lease,aid)
        keeper=self.g.find_artifact(self.lease,Path(bundle)/record['physical_archive'])
        self.g.bind_keeper(self.lease,aid,keeper)
        return result,aid

    def decode_verified_record(self,staging,logical,record,destination):
        """Pre-publication reader input: decoded hash proof, no false acceptance receipt."""
        import zstandard as zstd
        destination=Path(destination)
        require(destination.name==Path(logical).name,'PRESERVE_LOGICAL_READER_FILENAME')
        archive=safe_path(Path(staging)/record['physical_archive'],self.root)
        require(sha(archive)==record['stored_sha256'],'PREPUBLICATION_STORED_SHA_MISMATCH')
        self.g.governed_mkdir(self.lease,destination.parent)
        unit=self.g.allocation_unit
        cap=max(unit,((record['raw_bytes']+unit-1)//unit)*unit)
        aid=self.declare(destination,phase_role='DECODED',cap=cap)
        with archive.open('rb') as source,self.g.governed_open(self.lease,aid) as target:
            sink=self.store.BudgetWriter(target,destination.parent,record['raw_bytes'])
            zstd.ZstdDecompressor().copy_stream(source,sink,read_size=self.store.CHUNK,write_size=self.store.CHUNK)
        require(destination.stat().st_size==record['raw_bytes'] and sha(destination)==record['raw_sha256'],'PREPUBLICATION_DECODED_SHA_MISMATCH')
        keeper=self.g.find_artifact(self.lease,archive)
        self.g.bind_keeper(self.lease,aid,keeper)
        return destination,aid

    @property
    def manifest(self):
        return self.g.snapshot()['leases'][self.lease]['permit']['manifest_sha256']

    def validate_receipt(self,bundle,date):
        receipt=self.store.verify_bundle(bundle,self.manifest,date)
        checks={'stage12_exact_parity','stage13_exact_parity','candidate_identity','deterministic_replay','reader_compatibility'}
        require(checks<=set(receipt['required_checks']) and all(v is True for v in receipt['required_checks'].values()), 'PARITY_CONTRACT_UNPROVEN')
        if not self.fixture:
            require(self.selection and self.selection['decision_date']==date, 'FROZEN_SELECTION_REQUIRED')
            require(FULL_CHAIN<=set(receipt['artifacts']), 'FULL_CHAIN_RETENTION_REQUIRED')
            authority=self.selection['historical_manifest_record']
            require(receipt['artifacts']['valuation_stage08_12.jsonl']['raw_sha256']==authority['expected_stage12_sha256'] and receipt['artifacts']['pareto_dispositions.jsonl']['raw_sha256']==authority['expected_stage13_sha256'], 'HISTORICAL_ORACLE_MISMATCH')
            metadata=receipt.get('storage_artifacts',{})
            require(set(metadata)==set(receipt['artifacts']),'EVERY_ARCHIVE_REQUIRES_STORAGE_METADATA')
            for logical,record in receipt['artifacts'].items():
                m=metadata[logical]
                require(m['storage_class']==RC.REQUIRED_ACCEPTED_EVIDENCE and m['stored_sha256']==record['stored_sha256'] and m['raw_sha256']==record['raw_sha256'],'ARCHIVE_CLASS_OR_HASH_MISMATCH')
        require(receipt.get('storage_policy_sha256')==self.g.policy.sha256, 'RECEIPT_STORAGE_POLICY_MISMATCH')
        return receipt

    def publish(self,staging,accepted,date,*,inject=lambda stage:None):
        staging,accepted=Path(staging).absolute(),Path(accepted).absolute()
        safe_path(staging,self.root);safe_path(accepted,self.root)
        require(not accepted.exists(), 'IMMUTABLE_GENERATION_EXISTS')
        inject('before_receipt')
        self.validate_receipt(staging,date);inject('after_receipt')
        self.g.governed_mkdir(self.lease,accepted.parent)
        with self.g.transaction() as state:
            l=state['leases'][self.lease]
            require(l['active_date']==date and l['status']=='RUNNING', 'PUBLICATION_DATE_CONFLICT')
            self.g._capacity(state)
            require(staging.stat().st_dev==accepted.parent.stat().st_dev, 'CROSS_VOLUME_PUBLICATION')
            l['publication']={'state':'PROMOTION_PENDING','staging':str(staging),'accepted':str(accepted),'date':date,
                              'receipt_sha256':sha(staging/'acceptance_receipt.json')}
        with internal_io():
            self.store.promote(staging,accepted,self.manifest,date)
        inject('after_rename')
        return self.resume_publication(date,inject=inject)

    def resume_publication(self,date,*,inject=lambda stage:None):
        l=self.g.snapshot()['leases'][self.lease];p=l['publication']
        require(p and p['date']==date, 'NO_PUBLICATION_INTENT')
        accepted=Path(p['accepted']);staging=Path(p['staging'])
        require(accepted.exists() and not staging.exists(), 'INCOMPLETE_OR_CONFLICTING_PROMOTION')
        self.validate_receipt(accepted,date)
        require(sha(accepted/'acceptance_receipt.json')==p['receipt_sha256'], 'ORPHAN_RECEIPT_CHANGED')
        with self.g.transaction() as state:
            l=state['leases'][self.lease]
            for a in l['artifacts'].values():
                path=Path(a['path'])
                if path.is_relative_to(staging):a['path']=str(accepted/path.relative_to(staging))
            for name,claim in list(l['directory_claims'].items()):
                path=Path(name)
                if path.is_relative_to(staging):
                    del l['directory_claims'][name]
                    claim['storage_class']='REQUIRED_ACCEPTED_EVIDENCE'
                    l['directory_claims'][str(accepted/path.relative_to(staging))]=claim
            l['publication']['state']='PUBLISHED'
        # Existing checkpoint code owns COMPLETE_ACCEPTED and idempotent generation.
        # Volume lock also serializes recovery ledger writers, across processes.
        with self.g.transaction():
            checkpoint=self.store.commit_checkpoint(self.ledger,accepted,self.manifest,date)
        inject('after_checkpoint');inject('before_accounting')
        accounting=self.g.reconcile_date(self.lease,date=date,checkpoint=checkpoint,receipt_sha256=p['receipt_sha256'])
        inject('after_accounting')
        return checkpoint,accounting

    def verify_keeper(self,a):
        require(sha(a['path'])==a['stored_sha256'], 'KEEPER_STORED_SHA_MISMATCH')
        if a['codec']=='zstd':
            value,count=self.store.decoded_digest(a['path'],a['raw_bytes'])
            require(value==a['raw_sha256'] and count==a['raw_bytes'], 'KEEPER_DECODED_SHA_MISMATCH')

    def cleanup(self,aids,*,inject=lambda stage:None):
        l=self.g.snapshot()['leases'][self.lease];date=l['active_date']
        require(l['publication'] is not None,'NO_ACCEPTED_PUBLICATION')
        self.validate_receipt(l['publication']['accepted'],date)
        checkpoint=json.loads(self.ledger.read_text(encoding='utf-8'))
        records=release_verified_scratch(self.g,self.lease,aids,checkpoint=checkpoint,
            checkpoint_path=self.ledger,
            receipt_sha256=sha(Path(l['publication']['accepted'])/'acceptance_receipt.json'),verify_keeper=self.verify_keeper,
            journal_root=self.g.root/('cleanup_'+self.lease),inject=inject)
        accounting=self.g.reconcile_date(self.lease,date=date,checkpoint=checkpoint,receipt_sha256=l['publication']['receipt_sha256'])
        return records,accounting

    @staticmethod
    def frozen_selection(date,permit):
        require(sha(DESIGN/'bulk_recovery_manifest_v100.jsonl')==MANIFEST_SHA==permit['manifest_sha256'], 'FROZEN_MANIFEST_CHANGED')
        require(sha(DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl')==CALLS_SHA==permit['call_inputs_sha256'], 'FROZEN_CALL_INPUTS_CHANGED')
        require(date in permit['dates'], 'DATE_OUTSIDE_PERMIT')
        rows=[json.loads(line) for line in (DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl').read_text(encoding='utf-8-sig').splitlines()]
        selection=next((r for r in rows if r['decision_date']==date),None)
        require(selection is not None,'REUSE_ONLY_DATE_MUST_NOT_RECONSTRUCT')
        require(digest({r['decision_date']:r['binding'] for r in rows if r['decision_date'] in permit['dates']})==permit['binding_sha256'],'PRODUCER_CONFIG_BINDING_CHANGED')
        return selection

    def reconstruct_two_pass(self):
        """Future fresh single-date worker only; not called by this validation gate."""
        require(not self.fixture and self.selection,'REAL_FROZEN_WORKER_REQUIRED')
        l=self.g.snapshot()['leases'][self.lease];date=l['active_date']
        from signalforge.runtime.storage_governance_v100 import process_identity
        require(process_identity() in l['workers'] and process_identity()!=l['owner'], 'FRESH_DATE_WORKER_PROCESS_REQUIRED')
        selection=self.frozen_selection(date,l['permit'])
        require(selection==self.selection,'FROZEN_SELECTION_CHANGED')
        # Use the accepted worker's exact protection/loading/binding sequence.
        core=load_bound(CORE,CORE_SHA,'_governed_recovery_core_'+uuid.uuid4().hex)
        core.OUT=self.root/'.work'/date/l['dates'][date]['attempt_id']
        self.g.governed_mkdir(self.lease,core.OUT)
        expected=json.loads((DESIGN/'protected_authority_hashes_v100.json').read_text(encoding='utf-8'))['before']
        inputs=json.loads((DESIGN/'required_physical_input_sha_inventory_v100.json').read_text(encoding='utf-8'))
        # Accepted protection contract stays exhaustive. A future manual gate owns this cost.
        for name,value in {**expected,**inputs}.items():core.protect(ROOT/name,value)
        snapshots={x['sha256']:ROOT/x['path'] for x in core.read(core.AUTH/'source_snapshots_manifest_v100.json')}
        for value,path in snapshots.items():core.protect(path,value)
        with self.io_scope():
            core.load_source('signalforge.engines.forecasting.history_from_daily_state',snapshots['9bbf1a8c0da0185e4e6249f4bab70bab2402e069e8c8848fe8179d82c92553c6'],'9bbf1a8c0da0185e4e6249f4bab70bab2402e069e8c8848fe8179d82c92553c6')
            core.load_source('signalforge.engines.forecasting.historical_corrected_forecast_resolver_v100',snapshots['fade199fee1b3ef80191b59ae4495346c8cc0c55a088e24dee88f9d7d912fe8b'],'fade199fee1b3ef80191b59ae4495346c8cc0c55a088e24dee88f9d7d912fe8b')
            prepare=core.prepare_function(snapshots)
            results=[core.reconstruct(selection,replay,snapshots,prepare) for replay in (1,2)]
            inventories=[{p.name:sha(p) for p in (core.OUT/f'replay_{i}'/date).iterdir() if p.suffix=='.jsonl' or p.name.endswith('.jsonl.zst')} for i in (1,2)]
            require(inventories[0]==inventories[1],'TWO_PASS_PAYLOAD_DIVERGENCE')
            require(all(core.sha(ROOT/name)==value for name,value in core.PROTECTED.items()),'PROTECTED_AUTHORITY_CHANGED')
            # Results/log evidence are governed too; never restore open before writing.
            core.write(core.OUT/'worker_result_v100.json',{'decision_date':date,'results':results,'payload_hashes':inventories[0],
                'core_sha256':CORE_SHA,'manifest_sha256':self.manifest,'deterministic_replay':True,'protected_hashes':core.PROTECTED})
        return results,core.OUT

    def accept_reconstructed_date(self,results,attempt,*,reader_validator,inject=lambda stage:None):
        """Parent lifecycle: archive all first-pass chain and both-pass evidence.

        No engine calculation here. Validation callback is explicit and required;
        this API cannot declare Stage14 compatibility from file existence.
        """
        require(not self.fixture and self.selection and len(results)==2,'REAL_TWO_PASS_RESULTS_REQUIRED')
        l=self.g.snapshot()['leases'][self.lease];date=l['active_date'];attempt=Path(attempt)
        authority=self.selection['historical_manifest_record']
        for i,result in enumerate(results,1):
            require(result['decision_date']==date and result['replay']==i and result['classification']=='EXACT_HISTORICAL_PARITY','REPLAY_RESULT_BINDING')
            require(all(result[k] is True for k in ('stage12_exact_parity','stage13_exact_parity','candidate_identity_parity','historical_ordering_parity')),'EXACT_PARITY_REQUIRED')
        first=attempt/'replay_1'/date;second=attempt/'replay_2'/date
        require(FULL_CHAIN<={p.name for p in first.iterdir() if p.is_file()},'MISSING_FULL_CHAIN_ARTIFACT')
        for folder in (first,second):
            require(sha(folder/'valuation_stage08_12.jsonl')==authority['expected_stage12_sha256'] and sha(folder/'pareto_dispositions.jsonl')==authority['expected_stage13_sha256'],'EXACT_RAW_ORACLE_MISMATCH')
        one={p.name:sha(p) for p in first.iterdir() if p.name.endswith(('.jsonl','.jsonl.zst'))}
        two={p.name:sha(p) for p in second.iterdir() if p.name.endswith(('.jsonl','.jsonl.zst'))}
        require(one==two,'DETERMINISTIC_REPLAY_DIVERGENCE')
        staging=self.root/'.work'/date/('publish_'+l['dates'][date]['attempt_id'])
        artifacts={};keepers={};immutable=[];scratch=[]
        # Historical Stage02 is reference authority, never republished/reconstructed.
        source=ROOT/authority['stage02_path'];binding=self.selection['binding']
        for folder,prefix in ((first,''),(second,'replay2/')):
            for path in sorted(folder.iterdir()):
                require(path.is_file(),'UNEXPECTED_REPLAY_DIRECTORY')
                aid=self.g.find_artifact(self.lease,path);scratch.append(aid)
                if path.name.startswith('historical_option_chain.'):
                    ref={'path':str(source.absolute()),'authority_root':str(ROOT),'stored_sha256':sha(source),
                        'raw_sha256':sha(path),'raw_bytes':path.stat().st_size,
                        'codec':'zstd' if binding['stage06_chain_storage_mode']=='raw_JSONL' else 'raw'}
                    self.g.bind_reference_keeper(self.lease,aid,ref)
                    if ref not in immutable:immutable.append(ref)
                    continue
                logical=prefix+path.name
                rec,k=self.archive(path,staging/(logical.replace('/','__')+'.zst'),1024**3)
                artifacts[logical]=rec;keepers[logical]=k;self.g.bind_keeper(self.lease,aid,k)
        # Worker result, exact bindings, journal/progress and extraction proof are evidence.
        for path in sorted(attempt.iterdir()):
            if path.is_file():
                logical='worker/'+path.name
                rec,k=self.archive(path,staging/(logical.replace('/','__')+'.zst'),1024**3)
                artifacts[logical]=rec
                keepers[logical]=k
                aid=self.g.find_artifact(self.lease,path)
                # Snapshot appendable worker diagnostics now; no active child remains.
                with self.g.transaction() as state:state['leases'][self.lease]['artifacts'][aid]['mutable']=False
                self.g.bind_keeper(self.lease,aid,k);scratch.append(aid)
        require(reader_validator(staging,artifacts,self.selection,self) is True,'READER_COMPATIBILITY_NOT_PROVEN')
        registry=self.g.snapshot()['leases'][self.lease]['artifacts']
        scratch=list(dict.fromkeys(scratch+[aid for aid,a in registry.items() if a['date']==date and not a['deleted'] and a['storage_class']==RC.TEMPORARY_EXECUTION_ARTIFACT]))
        receipt={'decision_date':date,'manifest_sha256':self.manifest,'storage_policy_sha256':self.g.policy.sha256,
            'core_sha256':CORE_SHA,'producer_configuration_group':binding['producer_configuration_group'],
            'required_checks':{'stage12_exact_parity':True,'stage13_exact_parity':True,'candidate_identity':True,'deterministic_replay':True,'reader_compatibility':True},
            'artifacts':artifacts,'immutable_references':immutable,
            'storage_artifacts':{logical:{k:registry[aid][k] for k in ('storage_class','producer','retention_owner','run_id','manifest_sha256','policy_sha256','stored_sha256','raw_sha256','logical_bytes','allocated_bytes')} for logical,aid in keepers.items()}}
        self.atomic_json(staging/'acceptance_receipt.json',receipt)
        self.verify_bound_authorities()
        accepted=self.root/'accepted'/date/l['dates'][date]['attempt_id']
        cp,account=self.publish(staging,accepted,date,inject=inject)
        self.verify_bound_authorities()
        for aid in scratch:
            a=self.g.artifact(self.lease,aid)
            self.g.record_dependency_release(self.lease,aid,'archive_and_reader_validation',owner=l['run_id'],evidence_sha256=sha(accepted/'acceptance_receipt.json'),consumed_raw_sha256=a['raw_sha256'])
        records,account=self.cleanup(scratch)
        self.g.finish_date(self.lease,date)
        return {'decision_date':date,'checkpoint':cp,'accounting':account,'cleanup_records':records,'whole_history_authorized':False}

    def verify_bound_authorities(self):
        require(not self.fixture,'REAL_BOUND_AUTHORITY_CHECK_ONLY')
        baseline=json.loads((DESIGN/'protected_authority_hashes_v100.json').read_text(encoding='utf-8'))['before']
        inputs=json.loads((DESIGN/'required_physical_input_sha_inventory_v100.json').read_text(encoding='utf-8'))
        for name,expected in {**baseline,**inputs}.items():
            require(sha(ROOT/name)==expected,'PROTECTED_AUTHORITY_CHANGED:'+name)
