"""Fixture-scoped, append-only journal for prospective historical execution phases.

This module is deliberately not wired into a production controller. Construction
requires ``fixture_only=True`` until the proposed governance contract, source
qualification, and implementation gates have been accepted. It never mutates a
lease, attempt counter, permit, manifest, receipt, or checkpoint.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import threading
import time


SCHEMA = 'signalforge.historical_execution_phase_event.v100'
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_CONTEXT_FIELDS = (
    'continuation_id', 'batch_id', 'lease_id', 'decision_date',
    'attempt_id', 'attempt_count', 'max_attempts', 'retry_dates',
    'plan_sha256', 'batch_plan_sha256', 'source_binding_sha256',
    'permit_sha256', 'checkpoint_generation',
)
_EVENTS = {
    'ATTEMPT_RESERVED', 'WORKER_INVOCATION_CREATED', 'WORKER_REGISTERED',
    'RECONSTRUCTION_ENTERED', 'OUTPUTS_SEALED', 'PUBLICATION_INTENT',
    'PUBLICATION_COMMITTED', 'PUBLICATION_RECONCILIATION', 'ACCEPTED',
    'WORKER_FAILURE', 'INTERRUPTION', 'INVOCATION_REENTRY_AUTHORIZED',
}


class PhaseJournalBlocked(RuntimeError):
    """Fail-closed journal or lifecycle invariant violation."""


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise PhaseJournalBlocked(reason)


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True).encode('utf-8')


def _sha(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _valid_sha(value: object) -> bool:
    return (isinstance(value, str) and len(value) == 64 and
            all(char in '0123456789abcdef' for char in value))


def native_process_identity(pid: int | None = None) -> dict[str, int | str]:
    """Return PID plus OS process-start identity; PID alone is never sufficient."""
    pid = os.getpid() if pid is None else int(pid)
    if os.name != 'nt':
        raise PhaseJournalBlocked('NATIVE_PROCESS_IDENTITY_UNAVAILABLE')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        raise PhaseJournalBlocked('PROCESS_IDENTITY_OPEN_FAILED')
    created, exited, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
    try:
        if not kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited),
                                      ctypes.byref(kernel_time), ctypes.byref(user_time)):
            raise PhaseJournalBlocked('PROCESS_START_IDENTITY_UNAVAILABLE')
        start = (int(created.dwHighDateTime) << 32) | int(created.dwLowDateTime)
        return {'pid': pid, 'start_identity': str(start)}
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def _exclusive_lock(path: Path):
    key = str(path.resolve())
    with _LOCKS_GUARD:
        local_lock = _LOCKS.setdefault(key, threading.RLock())
    with local_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a+b') as stream:
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b'0')
                stream.flush()
                os.fsync(stream.fileno())
            stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                deadline = time.monotonic() + 10
                while True:
                    try:
                        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise PhaseJournalBlocked('JOURNAL_LOCK_TIMEOUT')
                        time.sleep(0.01)
                try:
                    yield
                finally:
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


class HistoricalExecutionPhaseJournal:
    """Hash-chained JSONL journal; test fixtures only until governance accepts it."""

    def __init__(self, path: str | Path, context: dict, *, fixture_only: bool = False):
        _require(fixture_only is True, 'LIVE_PHASE_JOURNAL_NOT_ENABLED')
        _require(isinstance(context, dict) and set(context) == set(_CONTEXT_FIELDS),
                 'PHASE_CONTEXT_SCHEMA_INVALID')
        _require(all(isinstance(context.get(key), str) and context[key]
                     for key in _CONTEXT_FIELDS if key not in {
                         'attempt_count', 'max_attempts', 'retry_dates',
                         'checkpoint_generation'}), 'PHASE_CONTEXT_IDENTITY_MISSING')
        _require(_valid_sha(context['plan_sha256']) and
                 _valid_sha(context['batch_plan_sha256']) and
                 _valid_sha(context['source_binding_sha256']) and
                 _valid_sha(context['permit_sha256']), 'PHASE_CONTEXT_HASH_INVALID')
        _require(type(context['attempt_count']) is int and context['attempt_count'] >= 1 and
                 type(context['max_attempts']) is int and context['max_attempts'] >= context['attempt_count'],
                 'PHASE_ATTEMPT_POLICY_INVALID')
        _require(isinstance(context['retry_dates'], list) and
                 all(isinstance(day, str) for day in context['retry_dates']),
                 'PHASE_RETRY_POLICY_INVALID')
        _require(type(context['checkpoint_generation']) is int and
                 context['checkpoint_generation'] >= 0, 'PHASE_CHECKPOINT_INVALID')
        self.path = Path(path)
        self.lock_path = self.path.with_name(self.path.name + '.lock')
        self.context = json.loads(_canonical(context))

    def _read_unlocked(self) -> list[dict]:
        if not self.path.exists():
            return []
        raw = self.path.read_bytes()
        _require(not raw or raw.endswith(b'\n'), 'PHASE_JOURNAL_INCOMPLETE_TAIL')
        records = []
        previous = '0' * 64
        for index, line in enumerate(raw.splitlines(), start=1):
            try:
                record = json.loads(line.decode('utf-8'))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise PhaseJournalBlocked('PHASE_JOURNAL_CORRUPT') from exc
            _require(isinstance(record, dict) and record.get('schema') == SCHEMA,
                     'PHASE_JOURNAL_SCHEMA_INVALID')
            claimed = record.get('record_sha256')
            body = dict(record)
            body.pop('record_sha256', None)
            _require(_valid_sha(claimed) and _sha(body) == claimed,
                     'PHASE_JOURNAL_HASH_MISMATCH')
            _require(record.get('sequence') == index and
                     record.get('previous_sha256') == previous,
                     'PHASE_JOURNAL_CHAIN_MISMATCH')
            _require(record.get('context') == self.context,
                     'PHASE_JOURNAL_CONTEXT_MISMATCH')
            records.append(record)
            previous = claimed
        self._validate_transitions(records)
        return records

    @staticmethod
    def _validate_transitions(records: list[dict]) -> None:
        if not records:
            return
        _require(records[0]['event_type'] == 'ATTEMPT_RESERVED' and
                 records[0].get('invocation_id') is None,
                 'PHASE_FIRST_EVENT_NOT_ATTEMPT_RESERVED')
        current_invocation = None
        invocation_ids: set[str] = set()
        step = 0
        ever_entered = False
        terminal_failure = False
        failure_before_entry = False
        pending_successor = None
        pending_successor_bindings = None
        last_worker_identity = None
        last_terminal_event = None
        reconciliation = None
        reentry_count = 0
        accepted = False
        for position, record in enumerate(records):
            event = record['event_type']
            invocation = record.get('invocation_id')
            payload = record.get('payload')
            _require(event in _EVENTS and isinstance(payload, dict),
                     'PHASE_EVENT_INVALID')
            if position == 0:
                context = record['context']
                _require(payload.get('attempt_id') == context['attempt_id'] and
                         payload.get('attempt_count') == context['attempt_count'] and
                         payload.get('max_attempts') == context['max_attempts'] and
                         payload.get('retry_dates') == context['retry_dates'],
                         'ATTEMPT_RESERVATION_BINDING_MISMATCH')
                continue
            _require(not accepted, 'PHASE_EVENT_AFTER_ACCEPTANCE')
            if event == 'WORKER_INVOCATION_CREATED':
                _require(isinstance(invocation, str) and invocation and
                         invocation not in invocation_ids, 'INVOCATION_ID_INVALID_OR_DUPLICATE')
                if current_invocation is None:
                    _require(step == 0 and not terminal_failure,
                             'INVOCATION_CREATION_OUT_OF_ORDER')
                else:
                    _require(terminal_failure and failure_before_entry and
                             pending_successor == invocation and reentry_count == 1,
                             'REENTRY_NOT_AUTHORIZED')
                for field in ('worker_code_sha256', 'interpreter_sha256', 'command_sha256'):
                    _require(_valid_sha(payload.get(field)), 'INVOCATION_CODE_BINDING_INVALID')
                if pending_successor_bindings is not None:
                    _require(payload['worker_code_sha256'] == pending_successor_bindings['worker_code_sha256'] and
                             payload['interpreter_sha256'] == pending_successor_bindings['interpreter_sha256'],
                             'SUCCESSOR_CODE_BINDING_MISMATCH')
                invocation_ids.add(invocation)
                current_invocation = invocation
                step = 1
                terminal_failure = False
                failure_before_entry = False
                last_terminal_event = None
                pending_successor = None
            elif event == 'WORKER_REGISTERED':
                _require(invocation == current_invocation and step == 1,
                         'WORKER_REGISTRATION_OUT_OF_ORDER')
                identity = payload.get('worker_process_identity')
                parent = payload.get('worker_parent_process_identity')
                launcher = payload.get('launcher_process_identity')
                controller = payload.get('controller_process_identity')
                _require(_valid_identity(identity) and _valid_identity(parent) and
                         _valid_identity(launcher) and _valid_identity(controller),
                         'WORKER_PROCESS_IDENTITY_INVALID')
                _require(identity != controller and launcher != controller,
                         'WORKER_IDENTITY_EQUALS_CONTROLLER')
                if identity == launcher:
                    _require(parent == controller, 'WORKER_PROCESS_CHAIN_MISMATCH')
                else:
                    _require(parent == launcher, 'WORKER_PROCESS_CHAIN_MISMATCH')
                last_worker_identity = identity
                step = 2
            elif event == 'RECONSTRUCTION_ENTERED':
                _require(invocation == current_invocation and step == 2,
                         'RECONSTRUCTION_ENTRY_OUT_OF_ORDER')
                _require(not ever_entered, 'RECONSTRUCTION_ENTRY_DUPLICATE')
                ever_entered = True
                step = 3
            elif event == 'OUTPUTS_SEALED':
                _require(invocation == current_invocation and step == 3,
                         'OUTPUT_SEALING_OUT_OF_ORDER')
                _require(_valid_sha(payload.get('archive_inventory_sha256')),
                         'SEALED_ARCHIVE_INVENTORY_UNBOUND')
                step = 4
            elif event == 'PUBLICATION_INTENT':
                _require(invocation == current_invocation and step == 4,
                         'PUBLICATION_INTENT_OUT_OF_ORDER')
                step = 5
            elif event == 'PUBLICATION_COMMITTED':
                _require(invocation == current_invocation and step == 5 and
                         _valid_sha(payload.get('publication_receipt_sha256')),
                         'PUBLICATION_COMMIT_INVALID')
                step = 6
            elif event == 'PUBLICATION_RECONCILIATION':
                _require(invocation == current_invocation and step == 6 and
                         terminal_failure and last_terminal_event == 'INTERRUPTION' and
                         ever_entered, 'PUBLICATION_RECONCILIATION_OUT_OF_ORDER')
                _require(_valid_identity(payload.get('reconciler_process_identity')) and
                         _valid_sha(payload.get('acceptance_receipt_sha256')) and
                         _valid_sha(payload.get('accounting_sha256')) and
                         type(payload.get('checkpoint_generation')) is int,
                         'PUBLICATION_RECONCILIATION_EVIDENCE_INVALID')
                reconciliation = payload
                step = 7
            elif event == 'ACCEPTED':
                _require(invocation == current_invocation and
                         ((step == 6 and not terminal_failure) or
                          (step == 7 and reconciliation is not None)) and
                         _valid_sha(payload.get('acceptance_receipt_sha256')) and
                         _valid_sha(payload.get('accounting_sha256')) and
                         type(payload.get('checkpoint_generation')) is int,
                         'ACCEPTANCE_EVIDENCE_INVALID')
                if reconciliation is not None:
                    _require(payload['acceptance_receipt_sha256'] == reconciliation['acceptance_receipt_sha256'] and
                             payload['accounting_sha256'] == reconciliation['accounting_sha256'] and
                             payload['checkpoint_generation'] == reconciliation['checkpoint_generation'],
                             'ACCEPTANCE_RECONCILIATION_MISMATCH')
                step = 8
                accepted = True
            elif event in ('WORKER_FAILURE', 'INTERRUPTION'):
                _require(invocation == current_invocation and current_invocation is not None and
                         not terminal_failure, 'WORKER_TERMINAL_EVENT_INVALID')
                terminal_failure = True
                last_terminal_event = event
                failure_before_entry = (not ever_entered and step < 3)
                _require(isinstance(payload.get('failure_class'), str) and
                         payload['failure_class'], 'FAILURE_CLASS_MISSING')
            elif event == 'INVOCATION_REENTRY_AUTHORIZED':
                _require(invocation == current_invocation and terminal_failure and
                         failure_before_entry and not ever_entered and reentry_count == 0,
                         'REENTRY_PHASE_NOT_ELIGIBLE')
                required = ('disposition_id', 'operator_identity', 'authorization_sha256',
                            'policy_sha256', 'successor_invocation_id',
                            'prior_worker_process_identity', 'prior_worker_exit_status',
                            'ownership_reconciliation_sha256', 'permit_validation_sha256',
                            'capacity_validation_sha256', 'source_validation_sha256',
                            'successor_worker_code_sha256', 'successor_interpreter_sha256',
                            'binding_sha256', 'permit_valid', 'capacity_valid', 'source_bindings_valid',
                            'no_conflicting_owner')
                _require(all(payload.get(key) not in (None, '') for key in required),
                         'REENTRY_AUTHORIZATION_INCOMPLETE')
                _require(_valid_sha(payload.get('authorization_sha256')) and
                         _valid_sha(payload.get('policy_sha256')) and
                         _valid_sha(payload.get('ownership_reconciliation_sha256')) and
                         _valid_sha(payload.get('permit_validation_sha256')) and
                         _valid_sha(payload.get('capacity_validation_sha256')) and
                         _valid_sha(payload.get('source_validation_sha256')) and
                         _valid_sha(payload.get('binding_sha256')) and
                         _valid_sha(payload.get('successor_worker_code_sha256')) and
                         _valid_sha(payload.get('successor_interpreter_sha256')),
                         'REENTRY_AUTHORIZATION_HASH_INVALID')
                _require(payload['binding_sha256'] == _sha(record['context']),
                         'REENTRY_AUTHORIZATION_BINDING_MISMATCH')
                _require(payload['prior_worker_exit_status'] == 'EXITED' and
                         _valid_identity(payload['prior_worker_process_identity']) and
                         payload['prior_worker_process_identity'] == last_worker_identity,
                         'PRIOR_WORKER_OWNERSHIP_UNRESOLVED')
                _require(payload['permit_valid'] is True and payload['capacity_valid'] is True and
                         payload['source_bindings_valid'] is True and
                         payload['no_conflicting_owner'] is True,
                         'REENTRY_GOVERNANCE_PREFLIGHT_FAILED')
                _require(isinstance(payload['successor_invocation_id'], str) and
                         payload['successor_invocation_id'] not in invocation_ids,
                         'SUCCESSOR_INVOCATION_ID_INVALID')
                pending_successor = payload['successor_invocation_id']
                pending_successor_bindings = {
                    'worker_code_sha256': payload['successor_worker_code_sha256'],
                    'interpreter_sha256': payload['successor_interpreter_sha256'],
                }
                reentry_count += 1
            else:
                raise PhaseJournalBlocked('PHASE_EVENT_UNSUPPORTED')

    def read(self) -> list[dict]:
        with _exclusive_lock(self.lock_path):
            return self._read_unlocked()

    def append(self, event_type: str, *, event_id: str, invocation_id: str | None = None,
               payload: dict | None = None, recorded_at: str | None = None) -> dict:
        _require(event_type in _EVENTS, 'PHASE_EVENT_UNSUPPORTED')
        _require(isinstance(event_id, str) and event_id, 'PHASE_EVENT_ID_REQUIRED')
        payload = {} if payload is None else payload
        _require(isinstance(payload, dict), 'PHASE_EVENT_PAYLOAD_INVALID')
        with _exclusive_lock(self.lock_path):
            records = self._read_unlocked()
            for prior in records:
                if prior.get('event_id') == event_id:
                    _require(prior['event_type'] == event_type and
                             prior.get('invocation_id') == invocation_id and
                             prior.get('payload') == payload,
                             'PHASE_EVENT_ID_CONFLICT')
                    return prior
            record = {
                'schema': SCHEMA,
                'sequence': len(records) + 1,
                'event_id': event_id,
                'event_type': event_type,
                'recorded_at': recorded_at or datetime.now(timezone.utc).isoformat(),
                'context': self.context,
                'invocation_id': invocation_id,
                'payload': payload,
                'previous_sha256': records[-1]['record_sha256'] if records else '0' * 64,
            }
            body = dict(record)
            record['record_sha256'] = _sha(body)
            candidate = records + [record]
            self._validate_transitions(candidate)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open('ab') as stream:
                stream.write(_canonical(record) + b'\n')
                stream.flush()
                os.fsync(stream.fileno())
            return record

    def binding_matches(self, expected_context: dict) -> bool:
        return expected_context == self.context


def _valid_identity(value: object) -> bool:
    return (isinstance(value, dict) and set(value) == {'pid', 'start_identity'} and
            type(value.get('pid')) is int and value['pid'] > 0 and
            isinstance(value.get('start_identity'), str) and bool(value['start_identity']))

