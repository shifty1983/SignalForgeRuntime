"""Mode-bound, physically preallocated writes; V100 admission remains authority.

No public raw descriptor, implicit mode switch, rename exemption, or hash cache.
Unsettled claims retain the entire existing reservation across interruption.
"""
from __future__ import annotations
import ctypes
import os
import threading
import time
from pathlib import Path

from signalforge.runtime.storage_governance_v100 import (
    VolumeGovernance, NativeFile, require, internal_io, _kernel, _Identity, CHUNK, sha,
)

MODE = 'PRODUCTION_SINGLE_PASS_ORACLE_VERIFIED'
EXTENT = 4 * 1024**2


class ProductionVolumeGovernance(VolumeGovernance):
    def __init__(self, *args, **kwargs):
        self._writers = []
        self.extent_inject = lambda phase: None
        self.measurements = {'extent_count': 0, 'write_count': 0,
                             'peak_allocated_bytes': 0, 'capacity_checks': 0,
                             'capacity_seconds': 0.0, 'barrier_seconds': 0.0}
        super().__init__(*args, **kwargs)

    def _capacity(self, state, *, extra=0):
        start = time.perf_counter()
        try:
            for writer in self._writers:
                lease = state['leases'].get(writer.lease)
                if (not lease or lease['status'] != 'RUNNING' or
                        lease['permit']['expires_epoch'] <= time.time()):
                    writer.stopped.set()
            return super()._capacity(state, extra=extra)
        except BaseException:
            for writer in self._writers:
                writer.stopped.set()
            raise
        finally:
            self.measurements['capacity_checks'] += 1
            self.measurements['capacity_seconds'] += time.perf_counter() - start

    def safe_stop(self, lease, reason):
        for writer in self._writers:
            if writer.lease == lease:
                writer.stopped.set()
        return super().safe_stop(lease, reason)

    def settle_write(self, lease, aid):
        with self.transaction() as state:
            super().settle_write(lease, aid)
            self.measurements['peak_allocated_bytes'] = max(
                self.measurements['peak_allocated_bytes'],
                state['leases'][lease]['allocated_bytes'])

    def governed_open(self, lease, aid, mode='xb', *, encoding=None, newline=None):
        permit = self.snapshot()['leases'][lease]['permit']
        require(permit.get('execution_mode') == MODE, 'EXPLICIT_PRODUCTION_MODE_REQUIRED')
        require(permit.get('extent_writer_sha256') == sha(Path(__file__)), 'EXTENT_IMPLEMENTATION_CHANGED')
        require(permit.get('extent_bytes') == EXTENT, 'UNBOUND_EXTENT_PARAMETER')
        require(permit.get('determinism_qualification_sha256') ==
                'ca32a3f520c473011c2314faef1af26ccc7dbf5e04bcfe2b1ef1801266bc87f4',
                'ACCEPTED_DETERMINISM_QUALIFICATION_REQUIRED')
        require(newline in (None, '', '\n', '\r', '\r\n'), 'UNSUPPORTED_NEWLINE')
        old = super().governed_open(lease, aid, mode, encoding=encoding, newline=newline)
        writer = ExtentWriter(self, lease, aid, old._stream, newline, permit)
        self._writers.append(writer)
        return writer


class ExtentWriter:
    def __init__(self, governance, lease, aid, stream, newline, permit):
        self.g, self.lease, self.aid, self._stream = governance, lease, aid, stream
        self.encoding = getattr(stream, 'encoding', None)
        self.newline = os.linesep if newline is None else newline or '\n'
        self.thread, self.pid = threading.get_ident(), os.getpid()
        self.expires = permit['expires_epoch']
        self.stopped = threading.Event()
        self.closed = False
        a = self.g.artifact(lease, aid)
        self._size, self._allocated, self.cap = a['logical_bytes'], a['allocated_bytes'], a['cap']
        self.file_id = a['file_id']
        import msvcrt
        self._native_handle = msvcrt.get_osfhandle(stream.fileno())
        self._native = _kernel()

    def _guard(self):
        require(not self.closed and not self.stopped.is_set(), 'EXTENT_WRITER_STOPPED')
        require(self.thread == threading.get_ident() and self.pid == os.getpid(),
                'EXTENT_WRITER_OWNER_CHANGED')
        require(time.time() < self.expires, 'WRITER_PERMIT_EXPIRED')
        identity = _Identity()
        require(self._native.GetFileInformationByHandle(self._native_handle,ctypes.byref(identity)),
                'EXTENT_DESCRIPTOR_INVALID')
        actual_id = f'{identity.volume}:{(identity.index_high << 32) | identity.index_low}'
        require(actual_id == self.file_id and identity.links == 1 and not identity.attributes & 0x400,
                'EXTENT_IDENTITY_LINK_OR_REPARSE_CHANGED')

    def _extend(self, needed):
        self._guard()
        self.flush()
        target = min(self.cap, max(needed, self._allocated + EXTENT))
        target = ((target + self.g.allocation_unit - 1)//self.g.allocation_unit)*self.g.allocation_unit
        require(target <= self.cap, 'ARTIFACT_ALLOCATED_CAP_EXCEEDED')
        with self.g.transaction() as state:
            l = state['leases'][self.lease]; a = l['artifacts'][self.aid]
            require(a['file_id'] == self.file_id, 'EXTENT_IDENTITY_CHANGED')
            self.g.check_write(self.lease, self.aid, target)
            a['extent_intent'] = {'state': 'PENDING', 'file_id': self.file_id,
                                 'target': target, 'date': a['date'],
                                 'attempt_id': a['attempt_id'], 'owner': a['retention_owner']}
        self.g.extent_inject('after_claim')
        self.g.prepare_allocation(self.lease, self.aid, target, self._stream)
        self.g.extent_inject('after_allocation')
        a = self.g.artifact(self.lease, self.aid)
        require(a['file_id'] == self.file_id and needed <= a['allocated_bytes'] <= target,
                'EXTENT_NATIVE_ENVELOPE_UNPROVEN')
        self._allocated = a['allocated_bytes']
        with self.g.transaction() as state:
            state['leases'][self.lease]['artifacts'][self.aid]['extent_intent']['state'] = 'CONFIRMED'
        self.g.measurements['extent_count'] += 1

    def write(self, data):
        self._guard()
        result = 0
        for offset in range(0, len(data), CHUNK):
            self._guard()
            part = data[offset:offset+CHUNK]
            encoded = part.replace('\n', self.newline).encode(self.encoding or 'utf-8') if isinstance(part, str) else part
            needed = self._size + len(encoded)
            require(needed <= self.cap, 'ARTIFACT_CAP_EXCEEDED')
            if needed > self._allocated:
                self._extend(needed)
            result += self._stream.write(part)
            self._size = needed
            self.g.measurements['write_count'] += 1
        return result

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        self._guard()
        start = time.perf_counter()
        self.g.check_write(self.lease, self.aid, self._size)
        with internal_io():
            self._stream.flush(); os.fsync(self._stream.fileno())
        self.g.settle_write(self.lease, self.aid)
        a = self.g.artifact(self.lease, self.aid)
        require(a['file_id'] == self.file_id and a['logical_bytes'] == self._size,
                'EXTENT_FLUSH_IDENTITY_OR_EOF_CHANGED')
        self._allocated = a['allocated_bytes']
        self.g.measurements['barrier_seconds'] += time.perf_counter() - start

    def fileno(self):
        raise RuntimeError('RAW_DESCRIPTOR_BYPASS_DENIED')

    def truncate(self, *args):
        raise RuntimeError('TRUNCATE_BYPASS_DENIED')

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close(seal=args[0] is None)

    def close(self, *, seal=True):
        if self.closed:
            return
        try:
            self.flush()
            # Release only this owned unpublished file's unused allocation tail.
            unit = self.g.allocation_unit
            target = ((self._size + unit - 1)//unit)*unit
            if target < self._allocated:
                with self.g.transaction() as state:
                    a = state['leases'][self.lease]['artifacts'][self.aid]
                    self.g.check_write(self.lease, self.aid, self._size)
                    require(a['hash_state'] == 'PENDING_NO_AUTHORITY' and
                            a['file_id'] == self.file_id, 'TAIL_RELEASE_NOT_OWNED_UNPUBLISHED')
                    a['tail_release_intent'] = {'target': target, 'file_id': self.file_id}
                import msvcrt
                allocation = ctypes.c_longlong(target)
                with internal_io():
                    handle = msvcrt.get_osfhandle(self._stream.fileno())
                    require(_kernel().SetFileInformationByHandle(handle, 5, ctypes.byref(allocation), ctypes.sizeof(allocation)),
                            'TAIL_RELEASE_NATIVE_FAILED')
                self.g.settle_write(self.lease, self.aid)
                a = self.g.artifact(self.lease, self.aid)
                require(a['allocated_bytes'] <= target and a['logical_bytes'] == self._size,
                        'TAIL_RELEASE_EOF_OR_ALLOCATION_CHANGED')
            with internal_io():
                self._stream.close()
            if seal:
                self.g.seal_artifact(self.lease, self.aid)
        finally:
            with internal_io():
                self._stream.close()
            self.closed = True
            self.g._writers.remove(self)
