"""Fail-closed I/O governance. No trading/reconstruction engines or legacy cleanup.

Native identity, pinned-handle deletion and intent journals follow the accepted
525 cleanup. Recovery completion remains the existing receipt/checkpoint pair.
"""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from dataclasses import dataclass, asdict
from enum import StrEnum
import ctypes
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import threading
import time
import uuid

GIB = 2**30
CHUNK = 256 * 1024
CONTROL_ALLOWANCE = 32 * 1024**2  # bounded old/new state + locks/metadata
STATE_LIMIT = 8 * 1024**2
_LOCAL_LOCKS: dict[str, threading.RLock] = {}
_LOCAL_GUARD = threading.Lock()
_INTERNAL_IO = ContextVar('signalforge_storage_internal_io', default=False)


@contextmanager
def internal_io():
    token = _INTERNAL_IO.set(True)
    try:
        yield
    finally:
        _INTERNAL_IO.reset(token)


class StorageBlocked(RuntimeError):
    pass


def require(condition, reason):
    if not condition:
        raise StorageBlocked(reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(CHUNK), b''):
            h.update(block)
    return h.hexdigest()


def valid_sha(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def durable_replace(source,target):
    """Bounded Windows sharing-violation retries, matching accepted atomic metadata."""
    k=_kernel()
    for attempt in range(8):
        if k.MoveFileExW(str(source),str(target),9):
            return
        code=ctypes.get_last_error()
        if code not in (5,32,33) or attempt==7:
            raise ctypes.WinError(code)
        time.sleep(0.02*(attempt+1))


def safe_path(path, root, *, allow_root=False):
    root, path = Path(root).absolute(), Path(path).absolute()
    require('..' not in path.parts and path.is_relative_to(root), 'OUTSIDE_OWNED_ROOT')
    require(allow_root or path != root, 'ROOT_OPERATION_DENIED')
    for p in (path, *path.parents):
        if p.exists() or p.is_symlink():
            info = p.lstat()
            require(not stat.S_ISLNK(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400,
                    'REPARSE_POINT_DENIED')
        if p == root:
            break
    require(path.resolve() == path, 'RESOLVED_PATH_MISMATCH')
    return path


class _Identity(ctypes.Structure):
    _fields_ = [('attributes', W.DWORD), ('creation', W.FILETIME), ('access', W.FILETIME),
                ('write', W.FILETIME), ('volume', W.DWORD), ('high', W.DWORD), ('low', W.DWORD),
                ('links', W.DWORD), ('index_high', W.DWORD), ('index_low', W.DWORD)]


class _Standard(ctypes.Structure):
    _fields_ = [('allocation', ctypes.c_longlong), ('size', ctypes.c_longlong),
                ('links', W.DWORD), ('pending', ctypes.c_ubyte), ('directory', ctypes.c_ubyte)]


class _Disposition(ctypes.Structure):
    _fields_ = [('delete', W.BOOLEAN)]


def _kernel():
    require(os.name == 'nt', 'WINDOWS_NATIVE_GOVERNANCE_REQUIRED')
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    signatures = {
        'CreateFileW': ([W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, W.HANDLE], W.HANDLE),
        'CloseHandle': ([W.HANDLE], W.BOOL),
        'GetFileInformationByHandle': ([W.HANDLE, ctypes.POINTER(_Identity)], W.BOOL),
        'GetFileInformationByHandleEx': ([W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD], W.BOOL),
        'GetFinalPathNameByHandleW': ([W.HANDLE, W.LPWSTR, W.DWORD, W.DWORD], W.DWORD),
        'ReadFile': ([W.HANDLE, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p], W.BOOL),
        'SetFilePointerEx': ([W.HANDLE, ctypes.c_longlong, ctypes.c_void_p, W.DWORD], W.BOOL),
        'SetFileInformationByHandle': ([W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD], W.BOOL),
        'MoveFileExW': ([W.LPCWSTR, W.LPCWSTR, W.DWORD], W.BOOL),
        'OpenProcess': ([W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
        'GetProcessTimes': ([W.HANDLE, ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME)], W.BOOL),
        'GetExitCodeProcess': ([W.HANDLE, ctypes.POINTER(W.DWORD)], W.BOOL),
        'GetDiskFreeSpaceW': ([W.LPCWSTR,ctypes.POINTER(W.DWORD),ctypes.POINTER(W.DWORD),ctypes.POINTER(W.DWORD),ctypes.POINTER(W.DWORD)],W.BOOL),
    }
    for name, (args, result) in signatures.items():
        getattr(k, name).argtypes = args
        getattr(k, name).restype = result
    return k


class NativeFile:
    """Measurement shares handles; cleanup pins content and denies write/delete sharing."""
    def __init__(self, path, root, *, delete=False, directory=False, pin=False):
        self.path = safe_path(path, root, allow_root=directory)
        self.k = _kernel()
        self.h = None
        self.delete = delete
        access = 0x80 if directory else 0x80000000 | (0x10000 if delete else 0)
        share = (3 if directory else 1) if pin or delete else 7
        handle = self.k.CreateFileW('\\\\?\\' + str(self.path), access, share, None, 3,
                                   0x00200000 | (0x02000000 if directory else 0), None)
        if handle == W.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.h = handle
        try:
            a, b = _Identity(), _Standard()
            if not self.k.GetFileInformationByHandle(handle, ctypes.byref(a)) or not self.k.GetFileInformationByHandleEx(handle, 1, ctypes.byref(b), ctypes.sizeof(b)):
                raise ctypes.WinError(ctypes.get_last_error())
            require(not a.attributes & 0x400 and bool(b.directory) == directory and not b.pending, 'UNSAFE_NATIVE_IDENTITY')
            buf = ctypes.create_unicode_buffer(32768)
            n = self.k.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
            require(0 < n < len(buf) and os.path.normcase(buf.value.removeprefix('\\\\?\\')) == os.path.normcase(str(self.path)), 'FINAL_HANDLE_PATH_MISMATCH')
            self.info = {'file_id': f'{a.volume}:{(a.index_high << 32) | a.index_low}',
                         'volume_id': str(a.volume), 'allocated_bytes': max(0, b.allocation),
                         'logical_bytes': b.size, 'link_count': b.links}
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self.h is not None:
            self.k.CloseHandle(self.h)
            self.h = None

    def hash(self):
        require(self.h is not None, 'CLOSED_HANDLE')
        if not self.k.SetFilePointerEx(self.h, 0, None, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        result, buf, count = hashlib.sha256(), ctypes.create_string_buffer(CHUNK), W.DWORD()
        while True:
            if not self.k.ReadFile(self.h, buf, len(buf), ctypes.byref(count), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if not count.value:
                return result.hexdigest()
            result.update(buf.raw[:count.value])

    def delete_exact(self, file_id):
        require(self.delete and self.info['file_id'] == file_id and self.info['link_count'] == 1, 'DELETE_IDENTITY_MISMATCH')
        d = _Disposition(True)
        if not self.k.SetFileInformationByHandle(self.h, 4, ctypes.byref(d), ctypes.sizeof(d)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.close()
        require(not self.path.exists(), 'DELETE_NOT_FINAL')


def process_identity(pid=None):
    pid = os.getpid() if pid is None else pid
    k = _kernel()
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        require(ctypes.get_last_error() == 87, 'PROCESS_IDENTITY_UNRESOLVED')
        return None
    try:
        exit_code = W.DWORD()
        if not k.GetExitCodeProcess(h,ctypes.byref(exit_code)):
            raise ctypes.WinError(ctypes.get_last_error())
        if exit_code.value != 259:
            return None
        times = [W.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *(ctypes.byref(t) for t in times)):
            raise ctypes.WinError(ctypes.get_last_error())
        return {'pid': pid, 'start': (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime}
    finally:
        k.CloseHandle(h)


def physical_inventory(paths, root):
    records, unique = {}, {}
    for path in paths:
        path = safe_path(path, root)
        with NativeFile(path, root) as handle:
            record = handle.info
        records[str(path)] = record
        unique[record['file_id']] = record['allocated_bytes']
    return {'files': records, 'allocated_bytes': sum(unique.values()), 'unique_file_count': len(unique)}


@dataclass(frozen=True)
class StoragePolicy:
    hard_floor: int = 70 * GIB
    reserve: int = 5 * GIB
    margin: int = GIB
    stop_budget: int = 64 * 1024**2
    control_allowance: int = CONTROL_ALLOWANCE

    def __post_init__(self):
        require(self.hard_floor == 70*GIB and self.reserve == 5*GIB, 'FLOOR_RESERVE_IMMUTABLE')
        require(self.margin >= GIB and self.stop_budget >= 64*1024**2 and self.control_allowance >= CONTROL_ALLOWANCE, 'SAFETY_ALLOWANCE_REDUCED')

    @property
    def sha256(self):
        return digest(asdict(self))


class RetentionClass(StrEnum):
    IMMUTABLE_AUTHORITY = 'IMMUTABLE_AUTHORITY'
    REQUIRED_ACCEPTED_EVIDENCE = 'REQUIRED_ACCEPTED_EVIDENCE'
    REPRODUCIBLE_INTERMEDIATE = 'REPRODUCIBLE_INTERMEDIATE'
    TEMPORARY_EXECUTION_ARTIFACT = 'TEMPORARY_EXECUTION_ARTIFACT'
    DISPOSABLE_AUDIT_EXPERIMENT_OUTPUT = 'DISPOSABLE_AUDIT_EXPERIMENT_OUTPUT'


class VolumeGovernance:
    """One bounded state file per volume. Test free-space injection is explicit."""
    def __init__(self, state_root, *, policy=None, free_provider=None, fixture_mode=False):
        self.root = Path(state_root).absolute()
        self.policy = policy or StoragePolicy()
        require(free_provider is None or fixture_mode, 'FREE_OVERRIDE_REQUIRES_FIXTURE_MODE')
        self.fixture_mode = fixture_mode
        if not fixture_mode:
            repository = Path(__file__).resolve().parents[3]
            with NativeFile(repository, repository, directory=True) as h:
                expected_root = repository/'artifacts/storage_governance'/h.info['volume_id']
            require(self.root == expected_root, 'SINGLE_VOLUME_STATE_ROOT_REQUIRED')
        probe = next(p for p in (self.root, *self.root.parents) if p.exists())
        self._free = free_provider or (lambda: shutil.disk_usage(probe).free)
        require(self._free() >= self.policy.hard_floor + self.policy.reserve + self.policy.margin + self.policy.control_allowance, 'STORAGE_BOOTSTRAP_DENIED')
        safe_path(self.root, self.root, allow_root=True)
        with internal_io():
            self.root.mkdir(parents=True, exist_ok=True)
        with NativeFile(self.root, self.root, directory=True) as h:
            self.volume_id = h.info['volume_id']
        values=[W.DWORD() for _ in range(4)]
        if not _kernel().GetDiskFreeSpaceW(self.root.anchor,*(ctypes.byref(v) for v in values)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.allocation_unit=values[0].value*values[1].value
        require(self.allocation_unit>0,'UNKNOWN_ALLOCATION_UNIT')
        self.state_path, self.lock_path = self.root/'admission_state_v100.json', self.root/'volume.lock'
        self.local = threading.local()
        with _LOCAL_GUARD:
            self.thread_lock = _LOCAL_LOCKS.setdefault(str(self.root), threading.RLock())
        with self.transaction() as state:
            require(state['policy_sha256'] == self.policy.sha256 and state['volume_id'] == self.volume_id, 'POLICY_VOLUME_MISMATCH')

    @contextmanager
    def transaction(self):
        import msvcrt
        if hasattr(self.local, 'state'):
            with internal_io():
                yield self.local.state
            return
        with internal_io(), self.thread_lock, self.lock_path.open('a+b') as lock:
            if lock.tell() == 0:
                lock.write(b'0'); lock.flush(); os.fsync(lock.fileno())
            deadline = time.monotonic() + 10
            while True:
                try:
                    lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    require(time.monotonic() < deadline, 'VOLUME_LOCK_TIMEOUT')
                    time.sleep(0.01)
            try:
                if self.state_path.exists():
                    envelope = json.loads(self.state_path.read_text(encoding='utf-8'))
                    state = envelope['state']
                    require(envelope['sha256'] == digest(state), 'STATE_DIGEST_MISMATCH')
                    require(state['policy_sha256'] == self.policy.sha256 and state['volume_id'] == self.volume_id, 'POLICY_VOLUME_MISMATCH')
                    require(state['fixture_mode'] == self.fixture_mode, 'FIXTURE_STATE_CANNOT_BECOME_PRODUCTION')
                    require(not state.get('failed_lease_retirements') or getattr(self, 'failed_retirement_aware', False),
                            'FAILED_RETIREMENT_READER_UPGRADE_REQUIRED')
                else:
                    state = {'generation': 0, 'volume_id': self.volume_id, 'policy_sha256': self.policy.sha256, 'fixture_mode':self.fixture_mode, 'leases': {}}
                before = canonical(state)
                self.local.state = state
                try:
                    yield state
                finally:
                    del self.local.state
                if canonical(state) != before or not self.state_path.exists():
                    state['generation'] += 1
                    payload = canonical({'state': state, 'sha256': digest(state)})
                    require(len(payload) <= STATE_LIMIT, 'CONTROL_STATE_CAP_EXCEEDED')
                    require(self._free() >= self.policy.hard_floor + self.policy.reserve, 'NO_SAFE_METADATA_CAPACITY')
                    temp = self.state_path.with_suffix('.json.tmp')
                    with temp.open('wb') as stream:
                        stream.write(payload); stream.flush(); os.fsync(stream.fileno())
                    durable_replace(temp,self.state_path)
            finally:
                lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)

    def snapshot(self):
        with self.transaction() as state:
            return json.loads(canonical(state))

    def _required(self, state, *, extra=0):
        return (self.policy.hard_floor + self.policy.reserve + self.policy.margin + self.policy.control_allowance + extra +
                sum(max(0, l['peak_cap'] - l['allocated_bytes']) + l['stop_remaining'] for l in state['leases'].values() if l['status'] != 'CLOSED'))

    def _capacity(self, state, *, extra=0):
        require(self._free() >= self._required(state, extra=extra), 'STORAGE_ADMISSION_DENIED')

    def admit_batch(self, permit, *, accepted_permit_sha256, owned_root, peak_cap):
        require(digest(permit) == accepted_permit_sha256, 'PERMIT_DIGEST_MISMATCH')
        required = {'run_id','scope','dates','manifest_sha256','call_inputs_sha256','binding_sha256','policy_sha256','retained_cap','date_caps','max_attempts','retry_dates','expires_epoch','known_writers'}
        require(required <= set(permit), 'INCOMPLETE_BATCH_PERMIT')
        require(permit['scope'] == 'BOUNDED_BATCH' and permit['known_writers'] is True, 'BOUNDED_KNOWN_WRITER_PERMIT_REQUIRED')
        require(permit['policy_sha256'] == self.policy.sha256 and permit['expires_epoch'] > time.time(), 'PERMIT_POLICY_OR_EXPIRY')
        require(permit['dates'] and len(set(permit['dates'])) == len(permit['dates']) and all(d in permit['date_caps'] for d in permit['dates']), 'INVALID_DATE_LIST')
        require(len(permit['dates']) < 1254, 'WHOLE_HISTORY_PERMIT_NOT_AUTHORIZED')
        require(all(valid_sha(permit[k]) for k in ('manifest_sha256','call_inputs_sha256','binding_sha256')), 'INVALID_BINDING_DIGEST')
        require(isinstance(peak_cap, int) and peak_cap > 0 and permit['retained_cap'] > 0, 'INVALID_CAP')
        require(peak_cap >= permit['retained_cap'] + max(permit['date_caps'].values()), 'PEAK_PLAN_UNDER_RESERVED')
        if not self.fixture_mode:
            require('phase_caps' in permit and set(permit['phase_caps'])=={'RAW_REPLAY','ARCHIVE_STAGING','DECODED','EVIDENCE'}, 'PHASE_CAPS_REQUIRED')
            require(all(isinstance(v,int) and v>0 for v in permit['phase_caps'].values()), 'INVALID_PHASE_CAP')
        root = Path(owned_root).absolute()
        safe_path(root, root, allow_root=True)
        require(not root.exists(), 'FRESH_RUN_NAMESPACE_REQUIRED')
        # Do not create workspace until the capacity check commits.
        with self.transaction() as state:
            require(all(l['run_id'] != permit['run_id'] for l in state['leases'].values()), 'RUN_ID_ALREADY_EXISTS')
            self._capacity(state, extra=peak_cap+self.policy.stop_budget)
            lease = uuid.uuid4().hex
            state['leases'][lease] = {'run_id': permit['run_id'], 'permit_sha256': accepted_permit_sha256,
                'permit': permit, 'owned_root': str(root), 'owner': process_identity(), 'workers': [],
                'peak_cap': peak_cap, 'allocated_bytes': 0, 'stop_remaining': self.policy.stop_budget,
                'retained_bytes': 0, 'status': 'ADMITTED', 'active_date': None, 'dates': {}, 'artifacts': {},
                'directory_claims': {},
                'publication': None, 'accounting': {}, 'ledger_generation': None}
        try:
            with internal_io():
                root.mkdir(parents=True)
            with NativeFile(root, root, directory=True) as h:
                require(h.info['volume_id'] == self.volume_id, 'WORKSPACE_VOLUME_MISMATCH')
        except BaseException:
            self.mark_failed(lease, 'WORKSPACE_PREPARATION_FAILURE')
            raise
        return lease

    def attach_worker(self, lease):
        with self.transaction() as state:
            l = state['leases'][lease]
            require(l['status'] == 'RUNNING' and not l['workers'], 'SINGLE_WORKER_REQUIRED')
            require(self.fixture_mode or process_identity()!=l['owner'], 'FRESH_WORKER_REQUIRED')
            l['workers'].append(process_identity())

    def reserve_date(self, lease, date, *, retry=False):
        with self.transaction() as state:
            l = state['leases'][lease]; permit = l['permit']
            require(permit['expires_epoch'] > time.time(), 'PERMIT_EXPIRED')
            require(date in permit['dates'], 'DATE_NOT_PERMITTED')
            require(l['active_date'] is None, 'ACTIVE_DATE_EXISTS')
            require(l['status'] in ('ADMITTED','BETWEEN_DATES') or retry and l['status'] == 'FAILED_BLOCKED', 'BATCH_STOPPED')
            previous = l['dates'].get(date)
            require(not previous or previous['state'] != 'COMPLETE_ACCEPTED', 'COMPLETE_DATE_REUSE_ONLY')
            count = (previous or {}).get('attempts', 0)
            require(count < permit['max_attempts'] and (not count or retry and date in permit['retry_dates']), 'EXPLICIT_RETRY_REQUIRED')
            self._capacity(state)
            l['active_date'] = date; l['status'] = 'RUNNING'; l['workers'] = []
            l['dates'][date] = {'state':'RUNNING', 'attempts':count+1, 'start_allocated':l['allocated_bytes'], 'attempt_id':uuid.uuid4().hex}
            l['publication'] = None
            return l['dates'][date]['attempt_id']

    def declare_artifact(self, lease, path, *, storage_class, producer, owner, cap, consumers=(), logical_name=None, mutable=False, phase_role='RAW_REPLAY'):
        with self.transaction() as state:
            l = state['leases'][lease]
            require(l['status'] == 'RUNNING', 'NO_RUNNING_DATE')
            require(process_identity() in [l['owner'],*l['workers']], 'UNREGISTERED_WRITER_PROCESS')
            require(phase_role in ('RAW_REPLAY','ARCHIVE_STAGING','DECODED','EVIDENCE'), 'UNKNOWN_PHASE_ROLE')
            path = safe_path(path, l['owned_root'])
            try:
                retention = RetentionClass(storage_class)
            except ValueError:
                raise StorageBlocked('UNKNOWN_RETENTION_CLASS') from None
            require(retention != RetentionClass.IMMUTABLE_AUTHORITY, 'RECOVERY_CANNOT_CREATE_AUTHORITY')
            require(owner and {'path','version','sha256','configuration_sha256'} <= set(producer) and valid_sha(producer['sha256']) and valid_sha(producer['configuration_sha256']), 'PRODUCER_OWNER_REQUIRED')
            require(isinstance(cap, int) and cap > 0 and cap <= l['peak_cap'], 'INVALID_ARTIFACT_CAP')
            require(not path.exists() and not any(a['path'] == str(path) for a in l['artifacts'].values()), 'EXISTING_OR_DECLARED_ARTIFACT')
            aid = uuid.uuid4().hex
            l['artifacts'][aid] = {'artifact_id':aid, 'path':str(path), 'logical_name':logical_name or path.name,
                'storage_class':retention.value, 'producer':producer, 'retention_owner':owner, 'run_id':l['run_id'],
                'manifest_sha256':l['permit']['manifest_sha256'], 'policy_sha256':self.policy.sha256,
                'date':l['active_date'], 'attempt_id':l['dates'][l['active_date']]['attempt_id'],
                'cap':cap, 'hash_state':'PENDING_NO_AUTHORITY', 'stored_sha256':None, 'raw_sha256':None,
                'phase_role':phase_role,
                'logical_bytes':0, 'allocated_bytes':0, 'file_id':None, 'codec':'raw', 'mutable':bool(mutable),
                'consumers':{c:{'owner':owner, 'state':'ACTIVE'} for c in consumers}, 'keeper':None, 'deleted':False,
                'representation_of':logical_name or path.name}
            return aid

    def artifact(self, lease, aid):
        return self.snapshot()['leases'][lease]['artifacts'][aid]

    def find_artifact(self, lease, path):
        path = str(Path(path).absolute())
        for aid, a in self.snapshot()['leases'][lease]['artifacts'].items():
            if a['path'] == path and not a['deleted']:
                return aid
        raise StorageBlocked('UNDECLARED_ARTIFACT')

    def check_write(self, lease, aid, upper_size):
        with self.transaction() as state:
            l = state['leases'][lease]; a = l['artifacts'][aid]
            require(l['status'] == 'RUNNING', 'WRITER_NOT_RUNNING')
            require(process_identity() in [l['owner'],*l['workers']], 'UNREGISTERED_WRITER_PROCESS')
            require(l['permit']['expires_epoch']>time.time(),'WRITER_PERMIT_EXPIRED')
            require(a['hash_state'] != 'SEALED_EXACT' or a['mutable'], 'SEALED_ARTIFACT_IMMUTABLE')
            self._capacity(state)
            require(upper_size <= a['cap'], 'ARTIFACT_CAP_EXCEEDED')
            # Conservative rounding + one allocation unit for encoding/metadata.
            unit=self.allocation_unit
            target=((upper_size+unit-1)//unit)*unit
            require(target<=a['cap'],'ARTIFACT_ALLOCATED_CAP_EXCEEDED')
            delta = max(0, target - a['allocated_bytes'])
            pending = sum(x.get('pending_allocation', 0) for key,x in l['artifacts'].items() if key != aid)
            metadata=sum(x['reserved_bytes'] for x in l['directory_claims'].values())
            require(l['allocated_bytes'] + pending + delta + metadata <= l['peak_cap'], 'LEASE_PEAK_EXCEEDED')
            date = l['dates'][l['active_date']]
            date_metadata=sum(x['reserved_bytes'] for x in l['directory_claims'].values() if x['date']==l['active_date'])
            require(l['allocated_bytes'] + pending + delta - date['start_allocated'] + date_metadata <= l['permit']['date_caps'][l['active_date']], 'DATE_CAP_EXCEEDED')
            phase_cap=l['permit'].get('phase_caps',{}).get(a['phase_role'])
            if phase_cap is not None:
                phase_used=sum(x['allocated_bytes']+x.get('pending_allocation',0) for key,x in l['artifacts'].items() if not x['deleted'] and x['date']==a['date'] and x['phase_role']==a['phase_role'] and key!=aid)
                require(phase_used+a['allocated_bytes']+delta<=phase_cap,'PHASE_CAP_EXCEEDED')
            a['hash_state'] = 'PENDING_NO_AUTHORITY'
            a['pending_allocation'] = delta
            # Keep lease's whole unspent bound reserved until measured after flush.
            return delta

    def prepare_allocation(self, lease, aid, upper_size, stream):
        """Reserve then explicitly allocate the rounded extent before content writes."""
        self.check_write(lease,aid,upper_size)
        record=self.artifact(lease,aid)
        target=((upper_size+self.allocation_unit-1)//self.allocation_unit)*self.allocation_unit
        if target<=record['allocated_bytes']:
            return
        import msvcrt
        with internal_io():
            handle=msvcrt.get_osfhandle(stream.fileno())
            allocation=ctypes.c_longlong(target)
            if not _kernel().SetFileInformationByHandle(handle,5,ctypes.byref(allocation),ctypes.sizeof(allocation)):
                raise ctypes.WinError(ctypes.get_last_error())
        self.settle_write(lease,aid)
        require(self.artifact(lease,aid)['allocated_bytes']<=target,'FILESYSTEM_ALLOCATION_ENVELOPE_VIOLATION')

    def settle_write(self, lease, aid):
        with self.transaction() as state:
            l = state['leases'][lease]; a = l['artifacts'][aid]
            with NativeFile(a['path'], l['owned_root']) as h:
                require(h.info['link_count'] == 1, 'HARDLINK_WRITER_DENIED')
                require(a['file_id'] in (None,h.info['file_id']), 'WRITER_FILE_ID_CHANGED')
                l['allocated_bytes'] += h.info['allocated_bytes']-a['allocated_bytes']
                a.update(h.info); a.pop('volume_id',None); a.pop('link_count',None)
                a['pending_allocation'] = 0
                require(a['logical_bytes'] <= a['cap'] and a['allocated_bytes']<=a['cap'] and l['allocated_bytes'] <= l['peak_cap'], 'ALLOCATION_CAP_EXCEEDED')
            self._capacity(state)

    def seal_artifact(self, lease, aid, *, raw_sha256=None, raw_bytes=None, codec='raw'):
        self.settle_write(lease, aid)
        with self.transaction() as state:
            l = state['leases'][lease]; a = l['artifacts'][aid]
            with NativeFile(a['path'], l['owned_root'], pin=True) as h:
                require(h.info['file_id'] == a['file_id'], 'SEAL_IDENTITY_CHANGED')
                a['stored_sha256'] = h.hash()
            a['raw_sha256'] = raw_sha256 or a['stored_sha256']
            require(valid_sha(a['raw_sha256']), 'RAW_DIGEST_REQUIRED')
            a['raw_bytes'] = a['logical_bytes'] if raw_bytes is None else raw_bytes
            a['codec'] = codec; a['hash_state'] = 'SEALED_EXACT'
            return dict(a)

    def governed_open(self, lease, aid, mode='xb', *, encoding=None, newline=None):
        require(mode in ('xb','wb','ab','x','w','a'), 'UNSUPPORTED_WRITE_MODE')
        a = self.artifact(lease, aid)
        path = safe_path(a['path'], self.snapshot()['leases'][lease]['owned_root'])
        if path.exists():
            with NativeFile(path, self.snapshot()['leases'][lease]['owned_root']) as h:
                require(h.info['link_count'] == 1 and h.info['file_id'] == a['file_id'], 'OPEN_FILE_IDENTITY_OR_LINK_CONFLICT')
        else:
            require(a['file_id'] is None, 'DECLARED_FILE_DISAPPEARED')
        self.check_write(lease, aid, path.stat().st_size if path.exists() else 0)
        # Caller creates directories via governed_mkdir. No create/truncate before check.
        with internal_io():
            stream = open(path, mode, encoding=encoding, newline=newline) if 'b' not in mode else open(path, mode)
        self.settle_write(lease, aid)
        return GovernedWriter(self, lease, aid, stream)

    def governed_mkdir(self, lease, path):
        with self.transaction() as state:
            l = state['leases'][lease]
            safe_path(path, l['owned_root'], allow_root=True)
            require(l['status'] == 'RUNNING', 'DIRECTORY_NOT_ADMITTED')
            self._capacity(state)
            missing=[]
            for parent in (Path(path).absolute(),*Path(path).absolute().parents):
                if parent.exists():break
                require(parent.is_relative_to(l['owned_root']),'DIRECTORY_OUTSIDE_NAMESPACE')
                missing.append(parent)
            metadata=sum(x['reserved_bytes'] for x in l['directory_claims'].values())+len(missing)*self.allocation_unit
            date_metadata=sum(x['reserved_bytes'] for x in l['directory_claims'].values() if x['date']==l['active_date'])+len(missing)*self.allocation_unit
            require(l['allocated_bytes']+metadata<=l['peak_cap'],'DIRECTORY_PEAK_CAP_EXCEEDED')
            require(l['allocated_bytes']-l['dates'][l['active_date']]['start_allocated']+date_metadata<=l['permit']['date_caps'][l['active_date']],'DIRECTORY_DATE_CAP_EXCEEDED')
            for parent in missing:
                l['directory_claims'][str(parent)]={'date':l['active_date'],'reserved_bytes':self.allocation_unit,'storage_class':'TEMPORARY_EXECUTION_ARTIFACT','owner':l['run_id'],'producer':'storage_governance_v100','hash_kind':'directory_metadata_claim_not_file_content'}
            Path(path).mkdir(parents=True, exist_ok=True)

    def bind_keeper(self, lease, aid, keeper_id):
        with self.transaction() as state:
            l = state['leases'][lease]; a = l['artifacts'][aid]; keeper = l['artifacts'][keeper_id]
            require(a['hash_state'] == keeper['hash_state'] == 'SEALED_EXACT' and a['raw_sha256'] == keeper['raw_sha256'], 'KEEPER_RAW_HASH_MISMATCH')
            require(keeper['storage_class'] == RetentionClass.REQUIRED_ACCEPTED_EVIDENCE, 'KEEPER_MUST_BE_REQUIRED_EVIDENCE')
            a['keeper'] = keeper_id

    def bind_reference_keeper(self, lease, aid, reference):
        """Stage02 source remains in place; accepted receipt binds this reference."""
        require({'path','stored_sha256','raw_sha256','raw_bytes','codec','authority_root'} <= set(reference), 'INCOMPLETE_AUTHORITY_REFERENCE')
        require(valid_sha(reference['stored_sha256']) and valid_sha(reference['raw_sha256']), 'REFERENCE_HASH_REQUIRED')
        with NativeFile(reference['path'],reference['authority_root'],pin=True) as h:
            require(h.hash()==reference['stored_sha256'], 'REFERENCE_SOURCE_CHANGED')
        with self.transaction() as state:
            l=state['leases'][lease];a=l['artifacts'][aid]
            require(a['hash_state']=='SEALED_EXACT' and a['raw_sha256']==reference['raw_sha256'], 'REFERENCE_REPRESENTATION_MISMATCH')
            require(not Path(reference['path']).is_relative_to(l['owned_root']), 'SOURCE_REFERENCE_NOT_EXTERNAL')
            a['reference_keeper']=dict(reference)

    def record_dependency_release(self, lease, aid, consumer, *, owner, evidence_sha256, consumed_raw_sha256):
        with self.transaction() as state:
            a = state['leases'][lease]['artifacts'][aid]
            edge = a['consumers'][consumer]
            require(owner == edge['owner'] and valid_sha(evidence_sha256) and consumed_raw_sha256 == a['raw_sha256'] and a['hash_state'] == 'SEALED_EXACT', 'CONSUMER_RELEASE_UNPROVEN')
            edge.update(state='RELEASED', evidence_sha256=evidence_sha256, consumed_raw_sha256=consumed_raw_sha256)

    def reconcile_date(self, lease, *, date, checkpoint, receipt_sha256):
        with self.transaction() as state:
            l = state['leases'][lease]
            require(l['active_date'] == date and l['status'] == 'RUNNING', 'ACCOUNTING_DATE_CONFLICT')
            entry = checkpoint['dates'][date]
            require(entry['state'] == 'COMPLETE_ACCEPTED' and entry['receipt_sha256'] == receipt_sha256 and entry['manifest_sha256'] == l['permit']['manifest_sha256'], 'CHECKPOINT_NOT_ACCEPTED')
            require(l['publication'] and l['publication']['state'] == 'PUBLISHED', 'PUBLICATION_NOT_VERIFIED')
            require(str(Path(entry['bundle']).resolve()) == l['publication']['accepted'] and sha(Path(entry['bundle'])/'acceptance_receipt.json') == receipt_sha256, 'PUBLISHED_RECEIPT_MISMATCH')
            # Enumerate owned files at phase boundaries, never the repository.
            declared = {a['path'] for a in l['artifacts'].values() if not a['deleted']}
            actual = {str(p) for p in Path(l['owned_root']).rglob('*') if p.is_file()}
            require(actual == declared, 'UNKNOWN_OWNED_FILES')
            totals = physical_inventory([Path(p) for p in sorted(actual)], l['owned_root'])
            retained = []
            for a in l['artifacts'].values():
                if a['deleted']:
                    continue
                record = totals['files'][a['path']]
                require(record['file_id'] == a['file_id'] and a['hash_state'] == 'SEALED_EXACT' and sha(a['path']) == a['stored_sha256'], 'ACCOUNTING_HASH_OR_IDENTITY_CONFLICT')
                if a['storage_class'] == RetentionClass.REQUIRED_ACCEPTED_EVIDENCE:
                    retained.append(Path(a['path']))
            retained_bytes = physical_inventory(retained, l['owned_root'])['allocated_bytes']
            require(retained_bytes <= l['permit']['retained_cap'] and totals['allocated_bytes'] <= l['peak_cap'], 'RETAINED_OR_PEAK_CAP_EXCEEDED')
            l['retained_bytes'] = retained_bytes; l['allocated_bytes'] = totals['allocated_bytes']
            l['ledger_generation'] = checkpoint['generation']
            l['accounting'][date] = {'checkpoint_generation':checkpoint['generation'], 'receipt_sha256':receipt_sha256,
                'actual_retained_bytes':retained_bytes, 'actual_owned_allocated_bytes':totals['allocated_bytes'],
                'available_bytes':self._free(), 'unique_file_count':totals['unique_file_count']}
            l['accounting'][date]['conservative_directory_metadata_claim_bytes']=sum(x['reserved_bytes'] for x in l['directory_claims'].values())
            self._capacity(state)
            return dict(l['accounting'][date])

    def finish_date(self, lease, date):
        with self.transaction() as state:
            l = state['leases'][lease]
            require(l['active_date'] == date and date in l['accounting'], 'ACCOUNTING_REQUIRED_BEFORE_NEXT_DATE')
            self._capacity(state)
            l['dates'][date]['state'] = 'COMPLETE_ACCEPTED'; l['active_date'] = None
            l['status'] = 'BETWEEN_DATES'; l['workers'] = []

    def mark_failed(self, lease, reason):
        with self.transaction() as state:
            l = state['leases'][lease]; l['status'] = 'FAILED_BLOCKED'; l['error'] = reason
            if l['active_date']:
                l['dates'][l['active_date']]['state'] = 'FAILED_BLOCKED'
                l['active_date'] = None

    def safe_stop(self, lease, reason):
        # Separate reserved budget. Only fixed-size evidence, never resume producers.
        with self.transaction() as state:
            l = state['leases'][lease]
            body = canonical({'run_id':l['run_id'], 'reason':reason, 'owner':process_identity(), 'status':'FAILED_BLOCKED'})
            require(len(body)+4096 <= l['stop_remaining'] and self._free() >= self.policy.hard_floor+self.policy.reserve+len(body)+4096, 'SAFE_STOP_EVIDENCE_UNAVAILABLE')
            path = self.root/('stop_'+lease[:8]+'_'+uuid.uuid4().hex[:8]+'.json')
            with path.open('xb') as f:
                f.write(body); f.flush(); os.fsync(f.fileno())
            l['stop_remaining'] -= len(body)+4096
            l['status'] = 'FAILED_BLOCKED'; l['error'] = reason
            if l['active_date']:
                l['dates'][l['active_date']]['state'] = 'FAILED_BLOCKED'
                l['active_date'] = None
            return path

    def resume_reconcile(self, lease, *, owner_identity, manifest_sha256, policy_sha256):
        with self.transaction() as state:
            l = state['leases'][lease]
            require(l['owner'] == owner_identity and l['permit']['manifest_sha256'] == manifest_sha256 and policy_sha256 == self.policy.sha256, 'RESUME_IDENTITY_BINDING_MISMATCH')
            observed = process_identity(owner_identity['pid'])
            require(observed is None or observed == owner_identity == process_identity(), 'LIVE_OR_REUSED_PID_CONFLICT')
            require(all(process_identity(w['pid']) is None or w==process_identity() for w in l['workers']), 'LIVE_OLD_WORKER_CONFLICT')
            # No automatic capacity release, expiry release or adoption here.
            self._capacity(state)
            l['owner'] = process_identity()
            return dict(l)

    def close_lease(self, lease):
        with self.transaction() as state:
            l = state['leases'][lease]
            require(l['status'] == 'BETWEEN_DATES' and set(l['accounting']) == set(l['permit']['dates']) and all(d['state'] == 'COMPLETE_ACCEPTED' for d in l['dates'].values()), 'BATCH_INCOMPLETE')
            l['status'] = 'CLOSED'  # accepted allocation already deducted from actual free

    def cleanup_eligibility(self, lease, aids, *, checkpoint, receipt_sha256, verify_keeper):
        l = self.snapshot()['leases'][lease]
        require(l['status'] == 'RUNNING' and l['active_date'] in l['accounting'], 'CLEANUP_ACCOUNTING_OR_RUN_REQUIRED')
        require(all(process_identity(w['pid']) is None for w in l['workers']), 'ACTIVE_WORKER_CLEANUP_DENIED')
        require(l['publication'] and l['publication']['state'] == 'PUBLISHED', 'CLEANUP_PUBLICATION_REQUIRED')
        date = l['active_date']; entry = checkpoint['dates'][date]
        require(checkpoint['generation'] == l['ledger_generation'] and entry['state'] == 'COMPLETE_ACCEPTED' and entry['receipt_sha256'] == receipt_sha256 == l['accounting'][date]['receipt_sha256'], 'CLEANUP_CHECKPOINT_CONFLICT')
        require(aids and len(set(aids)) == len(aids), 'EXACT_FILE_LIST_REQUIRED')
        rows = []
        for aid in aids:
            a = l['artifacts'][aid]
            require(a['storage_class'] in (RetentionClass.REPRODUCIBLE_INTERMEDIATE, RetentionClass.TEMPORARY_EXECUTION_ARTIFACT, RetentionClass.DISPOSABLE_AUDIT_EXPERIMENT_OUTPUT), 'PROTECTED_RETENTION_CLASS')
            require(a['date'] == date and a['hash_state'] == 'SEALED_EXACT' and not a['mutable'] and (a['keeper'] or a.get('reference_keeper')), 'CLEANUP_ARTIFACT_UNPROVEN')
            require(a['consumers'] and all(e['state']=='RELEASED' and valid_sha(e['evidence_sha256']) and e['consumed_raw_sha256']==a['raw_sha256'] for e in a['consumers'].values()), 'DEPENDENCY_NOT_RELEASED')
            if a['keeper']:
                keeper = l['artifacts'][a['keeper']]
                require(not keeper['deleted'] and keeper['storage_class'] == RetentionClass.REQUIRED_ACCEPTED_EVIDENCE and keeper['raw_sha256']==a['raw_sha256'] and keeper['hash_state']=='SEALED_EXACT', 'INVALID_KEEPER')
                require(Path(keeper['path']).is_relative_to(Path(l['publication']['accepted'])), 'KEEPER_NOT_PUBLISHED')
            else:
                keeper=a['reference_keeper']
                receipt=json.loads((Path(l['publication']['accepted'])/'acceptance_receipt.json').read_text(encoding='utf-8'))
                require(keeper in receipt.get('immutable_references',[]), 'REFERENCE_NOT_IN_ACCEPTED_RECEIPT')
            verify_keeper(keeper)
            path = safe_path(a['path'], l['owned_root'])
            require('.work' in path.relative_to(l['owned_root']).parts, 'SCRATCH_ONLY_CLEANUP')
            rows.append(dict(a))
        return rows


class GovernedWriter:
    def __init__(self, governance, lease, aid, stream):
        self.g, self.lease, self.aid, self._stream = governance, lease, aid, stream
        self.encoding = getattr(stream, 'encoding', None)
        self._size = stream.tell()  # binary or opaque text position, conservative after flush
        self.closed = False

    def write(self, data):
        require(not self.closed, 'WRITER_CLOSED')
        result = 0
        for offset in range(0, len(data), CHUNK):
            part = data[offset:offset+CHUNK]
            upper = len(part.encode(self.encoding or 'utf-8')) + part.count('\n') if isinstance(part,str) else len(part)
            self.g.prepare_allocation(self.lease, self.aid, self._size+upper,self._stream)
            result += self._stream.write(part)
            with internal_io():
                self._stream.flush(); os.fsync(self._stream.fileno())
            self.g.settle_write(self.lease,self.aid)
            self._size = self.g.artifact(self.lease,self.aid)['logical_bytes']
        return result

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        with internal_io():
            self._stream.flush(); os.fsync(self._stream.fileno())

    def fileno(self):
        raise StorageBlocked('RAW_DESCRIPTOR_BYPASS_DENIED')

    def truncate(self, *args):
        raise StorageBlocked('TRUNCATE_BYPASS_DENIED')

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close(seal=args[0] is None)

    def close(self, *, seal=True):
        if not self.closed:
            self.flush(); self._stream.close(); self.closed = True
            if seal:
                self.g.seal_artifact(self.lease,self.aid)


class CleanupJournal:
    """Hash-linked exact-file intents. Torn tail preserved in a new segment."""
    def __init__(self, root, allowed):
        self.root, self.allowed = Path(root), {a['artifact_id']:a for a in allowed}
        self.records = []; self.tail = '0'*64
        segments = sorted(self.root.glob('cleanup_*.jsonl'))
        for path in segments:
            lines = path.read_bytes().splitlines(keepends=True)
            for i,line in enumerate(lines):
                if not line.endswith(b'\n'):
                    require(path==segments[-1] and i==len(lines)-1, 'TORN_NONFINAL_JOURNAL')
                    break
                record = json.loads(line)
                claim = record.pop('record_sha256')
                require(claim==digest(record) and record['previous_sha256']==self.tail and record['artifact_id'] in self.allowed and record['event'] in ('INTENT','COMMIT'), 'CLEANUP_JOURNAL_CORRUPT')
                a=self.allowed[record['artifact_id']]
                require(record['path']==a['path'] and record['file_id']==a['file_id'] and record['original_sha256']==a['stored_sha256'], 'CLEANUP_SCOPE_CHANGED')
                record['record_sha256']=claim; self.records.append(record); self.tail=claim
        self.path=self.root/f'cleanup_{len(segments)+1:04}.jsonl'

    def append(self, event, row):
        record={'event':event, 'artifact_id':row['artifact_id'], 'path':row['path'], 'file_id':row['file_id'],
                'original_sha256':row['stored_sha256'], 'allocated_bytes':row['allocated_bytes'], 'previous_sha256':self.tail}
        record['record_sha256']=digest(record)
        with self.path.open('ab') as f:
            f.write(canonical(record)+b'\n');f.flush();os.fsync(f.fileno())
        self.tail=record['record_sha256'];self.records.append(record)


def release_verified_scratch(governance, lease, aids, *, checkpoint, checkpoint_path, receipt_sha256, verify_keeper, journal_root, inject=lambda stage:None):
    """Caller supplies rows only from cleanup_eligibility under controller lock.

    All handle/hash/active-owner proofs precede the first deletion. No directory
    deletion, no traversal-derived target list and no link following.
    """
    rows=governance.cleanup_eligibility(lease,aids,checkpoint=checkpoint,receipt_sha256=receipt_sha256,verify_keeper=verify_keeper)
    l=governance.snapshot()['leases'][lease]
    require(Path(journal_root).resolve().is_relative_to(governance.root), 'JOURNAL_ROOT_UNOWNED')
    # The lease's safe-stop budget also bounds exact-file cleanup journal growth.
    Path(journal_root).mkdir(exist_ok=True)
    journal=CleanupJournal(journal_root,rows)
    with governance.transaction() as state:
        current=state['leases'][lease]
        cost=sum((2-len([r for r in journal.records if r['artifact_id']==row['artifact_id']]))*4096 for row in rows)
        require(cost>=0,'INVALID_JOURNAL_SEQUENCE')
        require(cost <= current['stop_remaining'], 'CLEANUP_JOURNAL_CAP_EXCEEDED')
        governance._capacity(state)
        current['stop_remaining']-=cost
    with ExitStack() as handles:
        require(Path(checkpoint_path).absolute().is_relative_to(l['owned_root']),'CHECKPOINT_OUTSIDE_OWNED_ROOT')
        handles.enter_context(NativeFile(checkpoint_path,l['owned_root'],pin=True))
        receipt_handle=handles.enter_context(NativeFile(Path(l['publication']['accepted'])/'acceptance_receipt.json',l['owned_root'],pin=True))
        require(receipt_handle.hash()==receipt_sha256 and json.loads(Path(checkpoint_path).read_text(encoding='utf-8'))==checkpoint,'CHECKPOINT_CHANGED_AT_DELETE_BARRIER')
        # Hold authority/accepted keepers stable across the complete deletion barrier.
        for row in rows:
            if row.get('reference_keeper'):
                ref=row['reference_keeper']
                h=handles.enter_context(NativeFile(ref['path'],ref['authority_root'],pin=True))
                require(h.hash()==ref['stored_sha256'],'REFERENCE_CHANGED_AT_DELETE_BARRIER')
            else:
                keeper=l['artifacts'][row['keeper']]
                h=handles.enter_context(NativeFile(keeper['path'],l['owned_root'],pin=True))
                require(h.hash()==keeper['stored_sha256'],'KEEPER_CHANGED_AT_DELETE_BARRIER')
        pinned=set()
        for row in rows:
            for p in (Path(row['path']).parent,*Path(row['path']).parent.parents):
                if not p.is_relative_to(l['owned_root']):break
                if p not in pinned:
                    handles.enter_context(NativeFile(p,l['owned_root'],directory=True,pin=True));pinned.add(p)
        plans=[]
        for row in rows:
            events=[r['event'] for r in journal.records if r['artifact_id']==row['artifact_id']]
            require(events in ([],['INTENT'],['INTENT','COMMIT']), 'CLEANUP_EVENT_SEQUENCE')
            path=Path(row['path'])
            if not path.exists():
                require(events, 'MISSING_WITHOUT_DELETE_INTENT')
                if events==['INTENT']:journal.append('COMMIT',row)
                plans.append((row,None));continue
            require(events!=['INTENT','COMMIT'], 'COMMITTED_FILE_REAPPEARED')
            h=handles.enter_context(NativeFile(path,l['owned_root'],delete=True))
            require(h.info['file_id']==row['file_id'] and h.info['link_count']==1 and h.hash()==row['stored_sha256'], 'CLEANUP_HANDLE_PROOF_FAILED')
            plans.append((row,h))
        inject('all_proofs')
        for row,h in plans:
            if h:
                if not any(r['artifact_id']==row['artifact_id'] and r['event']=='INTENT' for r in journal.records):journal.append('INTENT',row)
                inject('after_intent')
                h.delete_exact(row['file_id']);inject('after_delete');journal.append('COMMIT',row)
            with governance.transaction() as state:
                a=state['leases'][lease]['artifacts'][row['artifact_id']]
                if not a['deleted']:
                    state['leases'][lease]['allocated_bytes']-=a['allocated_bytes'];a['deleted']=True
        return journal.records
