"""Immutable CLOSED metadata shards; unchanged v100 admission and write policy.

Transactions serialize only the active index. Readers resolve original lease
dictionaries lazily, with hash verification. No payload cleanup or migration.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path

from signalforge.runtime.storage_governance_v100 import (
    STATE_LIMIT, NativeFile, RetentionClass, canonical, digest, internal_io,
    require, safe_path, valid_sha, _kernel,
)
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance

FORMAT = 'IMMUTABLE_CLOSED_LEASE_V100'
INDEX_ENTRY_LIMIT = 2048


class LeaseView(dict):
    def __init__(self, entries, loader):
        super().__init__(entries)
        self.entries, self.loader, self.cache = entries, loader, {}

    def __iter__(self): return iter(self.entries)
    def __len__(self): return len(self.entries)

    def __getitem__(self, key):
        value = dict.__getitem__(self, key)
        if 'closed_archive' not in value: return value
        if key not in self.cache: self.cache[key] = self.loader(key, value)
        return self.cache[key]

    # Keep the original snapshot's JSON/dict reader contract. Full expansion
    # occurs only when a consumer explicitly iterates/serializes history.
    def get(self, key, default=None): return self[key] if key in self else default
    def items(self): return ((key, self[key]) for key in self)
    def values(self): return (self[key] for key in self)
    def copy(self): return {key:self[key] for key in self}


class TransactionLeases(dict):
    """JSON/items/values retain compact records; indexed reads resolve history."""
    def __init__(self, entries, loader):
        super().__init__(entries)
        self.view = LeaseView(entries, loader)
        self.original_refs = {k: canonical(v) for k, v in entries.items() if 'closed_archive' in v}

    def __getitem__(self, key):
        value = super().__getitem__(key)
        return self.view[key] if 'closed_archive' in value else value

    def get(self, key, default=None): return self[key] if key in self else default

    def verify_immutable(self):
        for key, raw in self.original_refs.items():
            require(key in self and canonical(dict.__getitem__(self, key)) == raw,
                    'ARCHIVED_INDEX_MUTATION_DENIED')
        for key, value in self.view.cache.items():
            require(digest(value) == self.view.entries[key]['closed_archive']['lease_sha256'],
                    'ARCHIVED_LEASE_MUTATION_DENIED')


class ArchiveVolumeGovernance(ProductionVolumeGovernance):
    @contextmanager
    def transaction(self):
        # Reuse the existing native volume lock, state digest, cap, durable
        # replacement and nested-transaction contract without copying history.
        with super().transaction() as state:
            if isinstance(state['leases'], TransactionLeases):
                yield state
                return
            table = TransactionLeases(state['leases'], self.load_closed)
            state['leases'] = table
            try:
                yield state
                table.verify_immutable()
            finally:
                state['leases'] = dict(table)

    def snapshot(self):
        with self.transaction() as state:
            result = json.loads(canonical(state))
        result['leases'] = LeaseView(result['leases'], self.load_closed)
        return result

    def index_snapshot(self):
        with self.transaction() as state:
            return json.loads(canonical(state))

    def load_closed(self, lease_id, entry):
        ref = entry['closed_archive']
        require(entry['status'] == 'CLOSED' and ref['format'] == FORMAT and
                ref['volume_id'] == self.volume_id and ref['policy_sha256'] == self.policy.sha256 and
                valid_sha(ref['lease_sha256']) and valid_sha(ref['file_sha256']), 'ARCHIVE_IDENTITY_CONFLICT')
        path = safe_path(self.root/'closed_leases'/f"{lease_id}_{ref['lease_sha256']}.json", self.root)
        require(ref['path'] == str(path), 'ARCHIVE_PATH_CONFLICT')
        with internal_io(), NativeFile(path, self.root, pin=True) as handle:
            require(handle.info['link_count'] == 1 and handle.info['logical_bytes'] <= STATE_LIMIT and
                    handle.hash() == ref['file_sha256'], 'ARCHIVE_FILE_HASH_CONFLICT')
            envelope = json.loads(path.read_bytes())
        value = envelope['lease']
        require(envelope['format'] == FORMAT and envelope['lease_id'] == lease_id and
                envelope['volume_id'] == self.volume_id and envelope['policy_sha256'] == self.policy.sha256 and
                envelope['lease_sha256'] == digest(value) == ref['lease_sha256'] and
                value['status'] == 'CLOSED' and value['run_id'] == entry['run_id'] and
                self.summary(value) == entry['accepted_dates'] and value['retained_bytes'] == entry['retained_bytes'],
                'ARCHIVE_RECORD_CONFLICT')
        return value

    @staticmethod
    def summary(value):
        return {date: {'receipt_sha256': account['receipt_sha256'],
                       'retained_bytes': account['actual_retained_bytes']}
                for date, account in sorted(value['accounting'].items())}

    def archive_closed(self, lease_id, *, verify_complete, inject=lambda phase: None):
        """Archive only after unchanged receipt validation and scratch release.

        Faults before index commit leave the original lease authoritative. A
        complete orphan/pending shard is verified and reused, never overwritten.
        Partial pending files fail closed and remain forensic evidence.
        """
        with self.transaction() as state:
            table = state['leases']
            value = table[lease_id]
            require(value['status'] == 'CLOSED' and not value['workers'] and value['active_date'] is None,
                    'ONLY_QUIESCENT_CLOSED_LEASES_ARCHIVABLE')
            dates = set(value['permit']['dates'])
            require(dates == set(value['dates']) == set(value['accounting']) and
                    all(x['state'] == 'COMPLETE_ACCEPTED' for x in value['dates'].values()), 'ARCHIVE_COMPLETION_UNPROVEN')
            require(all(a['deleted'] for a in value['artifacts'].values()
                        if a['storage_class'] != RetentionClass.REQUIRED_ACCEPTED_EVIDENCE),
                    'ARCHIVE_SCRATCH_UNRELEASED')
            require(value['publication'] and value['publication']['state'] == 'PUBLISHED', 'ARCHIVE_PUBLICATION_UNPROVEN')
            original_sha = digest(value)
            for date in sorted(dates):
                proof = verify_complete(lease_id, date)
                require(proof['receipt_sha256'] == value['accounting'][date]['receipt_sha256'] and
                        proof['actual_retained_bytes'] == value['accounting'][date]['actual_retained_bytes'],
                        'ARCHIVE_RECEIPT_ACCOUNTING_CONFLICT')
            require(digest(value) == original_sha, 'ARCHIVE_VERIFIER_MUTATED_LEASE')
            if 'closed_archive' in dict.__getitem__(table, lease_id):
                return dict(dict.__getitem__(table, lease_id)['closed_archive'])
            envelope = {'format': FORMAT, 'lease_id': lease_id, 'volume_id': self.volume_id,
                        'policy_sha256': self.policy.sha256, 'lease_sha256': original_sha, 'lease': value}
            payload = canonical(envelope)
            require(len(payload) <= STATE_LIMIT, 'ARCHIVE_SHARD_CONTROL_CAP')
            import hashlib
            file_sha = hashlib.sha256(payload).hexdigest()
            directory = safe_path(self.root/'closed_leases', self.root)
            final = directory/f'{lease_id}_{original_sha}.json'
            pending = final.with_suffix('.json.pending')
            # Actual free space already includes prior archives. Extra covers
            # shard publication plus allocation/metadata rounding; never frees
            # FAILED_BLOCKED reservations or reduces the protected floor.
            rounded = ((len(payload)+self.allocation_unit-1)//self.allocation_unit)*self.allocation_unit
            self._capacity(state, extra=2*rounded+4*self.allocation_unit)
            with internal_io():
                directory.mkdir(exist_ok=True)
                if not final.exists():
                    if not pending.exists():
                        with pending.open('xb') as stream:
                            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
                    with NativeFile(pending, self.root, pin=True) as handle:
                        require(handle.info['link_count'] == 1 and handle.hash() == file_sha,
                                'ARCHIVE_PENDING_HASH_CONFLICT')
                    inject('after_staging')
                    # WRITE_THROUGH, deliberately without REPLACE_EXISTING.
                    require(_kernel().MoveFileExW(str(pending), str(final), 8), 'IMMUTABLE_ARCHIVE_PROMOTION_FAILED')
                with NativeFile(final, self.root, pin=True) as handle:
                    require(handle.info['link_count'] == 1 and handle.hash() == file_sha, 'ARCHIVE_EXISTING_HASH_CONFLICT')
                    allocation = handle.info['allocated_bytes']
                inject('after_shard')
                ref = {'format': FORMAT, 'path': str(final), 'lease_sha256': original_sha,
                       'file_sha256': file_sha, 'volume_id': self.volume_id,
                       'policy_sha256': self.policy.sha256, 'allocated_bytes': allocation}
                entry = {'status': 'CLOSED', 'run_id': value['run_id'], 'closed_archive': ref,
                         'retained_bytes': value['retained_bytes'], 'accepted_dates': self.summary(value)}
                require(len(canonical(entry)) <= INDEX_ENTRY_LIMIT, 'CLOSED_INDEX_ENTRY_CAP')
                self.load_closed(lease_id, entry)
                inject('before_index')
                table[lease_id] = entry
        inject('after_index')
        # Independently reopen the durable state and archive after commit.
        require(digest(self.snapshot()['leases'][lease_id]) == original_sha, 'ARCHIVE_POSTCOMMIT_CONFLICT')
        return ref

    def metadata_accounting(self):
        index = self.index_snapshot()
        refs = [v['closed_archive'] for v in index['leases'].values() if 'closed_archive' in v]
        # Full directory inventory includes interrupted pending/orphan records.
        directory = self.root/'closed_leases'
        files = list(directory.iterdir()) if directory.exists() else []
        physical, identities = 0, set()
        for path in files:
            with NativeFile(path, self.root) as handle:
                require(handle.info['link_count'] == 1, 'ARCHIVE_METADATA_HARDLINK_DENIED')
                if handle.info['file_id'] not in identities:
                    physical += handle.info['allocated_bytes']; identities.add(handle.info['file_id'])
        return {'active_index_bytes': self.state_path.stat().st_size, 'active_index_cap_bytes': STATE_LIMIT,
                'archived_lease_count': len(refs), 'archive_physical_bytes': physical,
                'archive_file_count_including_pending': len(files),
                'remaining_failed_or_active_lease_count': sum(v['status'] != 'CLOSED' for v in index['leases'].values())}
