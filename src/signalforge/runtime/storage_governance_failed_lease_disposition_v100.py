"""Explicit failed-reservation retirement in the existing volume admission state.

FAILED_BLOCKED dictionaries stay byte-identical. A distinct immutable receipt,
not CLOSED or COMPLETE, removes only their unallocated peak/safe-stop hold.
Older writers fail closed at state loading. No physical evidence is released.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path

from signalforge.runtime.storage_governance_v100 import (
    NativeFile, STATE_LIMIT, canonical, digest, internal_io, process_identity,
    require, safe_path, sha, _kernel,
)
from signalforge.runtime.storage_governance_closed_lease_archive_v100 import (
    ArchiveVolumeGovernance, TransactionLeases,
)

FORMAT = 'FAILED_SUPERSEDED_RESERVATION_RETIRED_V100'
TARGET = 'b9c7d3e1033a446980d22991f6106343'
ORIGINAL_SHA = '119528ffd46b461797d0f415795a4696a67eadc8805d18a26d4e1a83dff52e9b'


def held(value):
    return max(0, value['peak_cap'] - value['allocated_bytes']) + value['stop_remaining']


def retirement_receipt(plan, *, authorized):
    return {'format': FORMAT, 'plan': plan, 'execution_authorized': authorized,
            'proposed_only': not authorized, 'original_failed_record_preserved': True,
            'physical_evidence_deleted': False, 'resume_permanently_prohibited': True,
            'future_allocations_permanently_prohibited': True,
            'storage_class': 'REQUIRED_ACCEPTED_EVIDENCE',
            'retention_owner': 'SIGNALFORGE_VOLUME_GOVERNANCE:'+plan['volume_id'],
            'run_id': 'failed_reservation_disposition_'+plan['lease_id'],
            'producer': {'module': 'storage_governance_failed_lease_disposition_v100',
                         'version': 'v100', 'sha256': plan['implementation_sha256']}}


class RetiredLeases(TransactionLeases):
    def __init__(self, entries, loader, retired):
        super().__init__(entries, loader)
        self.retired = set(retired)

    def __getitem__(self, key):
        require(key not in self.retired, 'RETIRED_LEASE_OPERATION_DENIED')
        return super().__getitem__(key)

    def get(self, key, default=None):
        return self[key] if key in self else default


class DispositionVolumeGovernance(ArchiveVolumeGovernance):
    failed_retirement_aware = True

    @contextmanager
    def transaction(self):
        with super().transaction() as state:
            if isinstance(state['leases'], RetiredLeases):
                yield state
                return
            refs = json.loads(canonical(state.get('failed_lease_retirements', {})))
            original_refs = canonical(refs)
            records = {key: digest(dict.__getitem__(state['leases'], key)) for key in refs}
            for key, ref in refs.items():
                self.load_retirement(key, ref, dict.__getitem__(state['leases'], key))
            original_table = state['leases']
            table = RetiredLeases(dict(original_table), self.load_closed, refs)
            state['leases'] = table
            try:
                yield state
                table.verify_immutable()
                require(all(digest(dict.__getitem__(table, key)) == value for key, value in records.items()),
                        'RETIRED_ORIGINAL_LEASE_MUTATION_DENIED')
                # Only the explicit retirement operation may add a disposition;
                # existing dispositions can never be replaced or removed.
                require(all(state.get('failed_lease_retirements', {}).get(k) == v for k, v in refs.items()) and
                        (canonical(state.get('failed_lease_retirements', {})) == original_refs or
                         getattr(self.local, 'retirement_commit', False)), 'RETIREMENT_INDEX_MUTATION_DENIED')
                for key, ref in state.get('failed_lease_retirements', {}).items():
                    self.load_retirement(key, ref, dict.__getitem__(table, key))
            finally:
                original_table.clear(); original_table.update(dict(table))
                state['leases'] = original_table
                if hasattr(self.local, 'retirement_commit'):
                    del self.local.retirement_commit

    def load_retirement(self, lease_id, ref, original):
        require(original['status'] == 'FAILED_BLOCKED' and digest(original) == ref['original_lease_sha256'] and
                ref['format'] == FORMAT and ref['volume_id'] == self.volume_id and
                ref['policy_sha256'] == self.policy.sha256, 'RETIREMENT_IDENTITY_CONFLICT')
        path = safe_path(self.root/'failed_retirements'/f"{lease_id}_{ref['plan_sha256']}.json", self.root)
        require(ref['path'] == str(path), 'RETIREMENT_PATH_CONFLICT')
        with internal_io(), NativeFile(path, self.root, pin=True) as handle:
            require(handle.info['link_count'] == 1 and handle.info['logical_bytes'] <= STATE_LIMIT and
                    handle.hash() == ref['file_sha256'] and handle.info['file_id'] == ref['file_id'],
                    'RETIREMENT_RECEIPT_HASH_CONFLICT')
            receipt = json.loads(path.read_bytes())
        plan = receipt['plan']
        require(receipt == retirement_receipt(plan, authorized=True), 'RETIREMENT_RECEIPT_SCHEMA_CONFLICT')
        require(receipt['format'] == FORMAT and receipt['execution_authorized'] is True and
                receipt['resume_permanently_prohibited'] is True and receipt['future_allocations_permanently_prohibited'] is True and
                receipt['original_failed_record_preserved'] is True and receipt['physical_evidence_deleted'] is False and
                digest(plan) == ref['plan_sha256'] and plan['lease_id'] == lease_id and
                plan['original_lease_sha256'] == digest(original) and plan['released_logical_bytes'] == held(original) and
                ref['released_logical_bytes'] == held(original) and plan['volume_id'] == self.volume_id and
                plan['policy_sha256'] == self.policy.sha256, 'RETIREMENT_RECEIPT_CONFLICT')
        return receipt

    def _required(self, state, *, extra=0):
        baseline = super()._required(state, extra=extra)
        released = 0
        for key, ref in state.get('failed_lease_retirements', {}).items():
            original = dict.__getitem__(state['leases'], key)
            self.load_retirement(key, ref, original)
            released += held(original)
        return baseline - released

    def metadata_accounting(self):
        result = super().metadata_accounting()
        directory = self.root/'failed_retirements'
        files = list(directory.iterdir()) if directory.exists() else []
        physical, identities = 0, set()
        for path in files:
            with NativeFile(path, self.root) as handle:
                require(handle.info['link_count'] == 1, 'RETIREMENT_METADATA_HARDLINK_DENIED')
                if handle.info['file_id'] not in identities:
                    physical += handle.info['allocated_bytes']; identities.add(handle.info['file_id'])
        refs = self.index_snapshot().get('failed_lease_retirements', {})
        result.update(retirement_receipt_physical_bytes=physical,
                      retirement_file_count_including_pending=len(files), retired_failed_lease_count=len(refs),
                      retired_logical_bytes=sum(ref['released_logical_bytes'] for ref in refs.values()))
        return result

    def validate_plan(self, lease_id, original, plan):
        require(original['status'] == 'FAILED_BLOCKED' and original['active_date'] is None and
                original['publication'] is None and not original['accounting'], 'FAILED_TERMINAL_SCOPE_REQUIRED')
        require(all(process_identity(p['pid']) != p for p in [original['owner'], *original['workers']]),
                'FAILED_OWNER_OR_WORKER_ACTIVE')
        require(plan['lease_id'] == lease_id and plan['original_lease_sha256'] == digest(original) and
                plan['released_logical_bytes'] == held(original) and plan['volume_id'] == self.volume_id and
                plan['policy_sha256'] == self.policy.sha256 and plan['implementation_sha256'] == sha(Path(__file__)),
                'RETIREMENT_PLAN_CONFLICT')
        require(sorted(plan['replacement_coverage']) == sorted(original['permit']['dates']) and
                all(p['accepted'] is True and p['identity_match'] is True and
                    p['raw_hash_reader_verification'] is True for p in plan['replacement_coverage'].values()),
                'ACCEPTED_REPLACEMENT_COVERAGE_UNPROVEN')
        require(plan['forensic_evidence_verified'] is True and plan['no_active_recovery_reference'] is True and
                plan['allocation_intents_settled'] is True, 'FAILED_FORENSIC_OR_RECOVERY_STATE_UNPROVEN')
        if not self.fixture_mode:
            require(lease_id == TARGET and digest(original) == ORIGINAL_SHA and
                    original['run_id'] == 'capacity_capped_v100_qualified_002' and
                    sorted(original['permit']['dates']) == ['2021-08-04', '2021-08-05'],
                    'ONLY_QUALIFIED_002_RETIREMENT_AUTHORIZED')

    def retire_failed(self, lease_id, plan, *, plan_sha256, authorize=False,
                      verify_eligibility, inject=lambda phase: None):
        require(authorize is True and digest(plan) == plan_sha256, 'EXPLICIT_RETIREMENT_PLAN_AUTHORIZATION_REQUIRED')
        with self.transaction() as state:
            original = dict.__getitem__(state['leases'], lease_id)
            self.validate_plan(lease_id, original, plan)
            require(verify_eligibility(lease_id) == plan, 'RETIREMENT_ELIGIBILITY_CHANGED')
            existing = state.get('failed_lease_retirements', {}).get(lease_id)
            if existing:
                require(existing['plan_sha256'] == plan_sha256, 'RETIREMENT_ALREADY_COMMITTED_DIFFERENT_PLAN')
                self.load_retirement(lease_id, existing, original)
                return existing
            receipt = retirement_receipt(plan, authorized=True)
            payload = canonical(receipt)
            require(len(payload) <= STATE_LIMIT, 'RETIREMENT_RECEIPT_CAP')
            rounded = ((len(payload)+self.allocation_unit-1)//self.allocation_unit)*self.allocation_unit
            self._capacity(state, extra=2*rounded+4*self.allocation_unit)
            directory = safe_path(self.root/'failed_retirements', self.root)
            final = directory/f'{lease_id}_{plan_sha256}.json'; pending = final.with_suffix('.json.pending')
            file_sha = hashlib.sha256(payload).hexdigest()
            with internal_io():
                directory.mkdir(exist_ok=True)
                if not final.exists():
                    if not pending.exists():
                        with pending.open('xb') as stream:
                            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
                    with NativeFile(pending, self.root, pin=True) as handle:
                        require(handle.info['link_count'] == 1 and handle.hash() == file_sha,
                                'RETIREMENT_PENDING_HASH_CONFLICT')
                    inject('after_staging')
                    require(_kernel().MoveFileExW(str(pending), str(final), 8), 'IMMUTABLE_RETIREMENT_PROMOTION_FAILED')
                with NativeFile(final, self.root, pin=True) as handle:
                    require(handle.info['link_count'] == 1 and handle.hash() == file_sha, 'RETIREMENT_EXISTING_HASH_CONFLICT')
                    ref = {'format': FORMAT, 'path': str(final), 'file_sha256': file_sha,
                           'file_id': handle.info['file_id'], 'allocated_bytes': handle.info['allocated_bytes'],
                           'plan_sha256': plan_sha256, 'original_lease_sha256': digest(original),
                           'released_logical_bytes': held(original), 'volume_id': self.volume_id,
                           'policy_sha256': self.policy.sha256}
                inject('after_receipt')
                self.load_retirement(lease_id, ref, original)
                inject('before_index')
                self.local.retirement_commit = True
                # The marker survives through outer transaction validation.
                state.setdefault('failed_lease_retirements', {})[lease_id] = ref
        inject('after_index')
        self.load_retirement(lease_id, self.index_snapshot()['failed_lease_retirements'][lease_id],
                             self.snapshot()['leases'][lease_id])
        return ref
