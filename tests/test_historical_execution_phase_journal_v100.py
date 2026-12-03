from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from signalforge.runtime.historical_execution_phase_journal_v100 import (  # noqa: E402
    HistoricalExecutionPhaseJournal,
    PhaseJournalBlocked,
    native_process_identity,
)


@pytest.fixture
def tmp_path():
    # The managed runner applies restrictive ACLs to Python-created directories.
    # This isolated folder is pre-created by the PowerShell test invocation;
    # ordinary developer environments create it here when absent.
    path = (ROOT / 'tests' / '.phase_journal_fixture_root').resolve()
    path.mkdir(parents=True, exist_ok=True)
    owned = ('phase.jsonl', 'phase.jsonl.lock', 'fixture_worker.py',
             'fixture_import_failure.py', 'fixture_append_failure.py',
             'fixture_disposition_crash.py', 'fixture_reentry_worker.py',
             'batch-0002-phase.jsonl', 'batch-0002-phase.jsonl.lock')
    for name in owned:
        (path / name).unlink(missing_ok=True)
    try:
        yield path
    finally:
        for name in owned:
            (path / name).unlink(missing_ok=True)


H = 'a' * 64
H2 = 'b' * 64
H3 = 'c' * 64
H4 = 'd' * 64
H5 = 'e' * 64
INV1 = 'invocation-1'
INV2 = 'invocation-2'


def context():
    return {
        'continuation_id': 'fixture-run',
        'batch_id': 'fixture-batch-0001',
        'lease_id': 'fixture-lease',
        'decision_date': '2026-10-21',
        'attempt_id': 'attempt-1',
        'attempt_count': 1,
        'max_attempts': 1,
        'retry_dates': [],
        'plan_sha256': H,
        'batch_plan_sha256': H2,
        'source_binding_sha256': H3,
        'permit_sha256': H4,
        'checkpoint_generation': 3,
    }


def journal(tmp_path, *, fixture_only=True):
    return HistoricalExecutionPhaseJournal(
        tmp_path / 'phase.jsonl', context(), fixture_only=fixture_only
    )


def append_reserved(j):
    return j.append('ATTEMPT_RESERVED', event_id='reserved-1', payload={
        'controller_process_identity': fake_identity(9001, 'controller-start'),
        'attempt_id': 'attempt-1', 'attempt_count': 1,
        'max_attempts': 1, 'retry_dates': [],
    })


def fake_identity(pid, start):
    return {'pid': pid, 'start_identity': start}


def invocation_payload(code=H2, interpreter=H3):
    return {'worker_code_sha256': code, 'interpreter_sha256': interpreter,
            'command_sha256': H4}


def register(j, invocation=INV1, identity=None):
    worker = identity or fake_identity(9002, f'{invocation}-start')
    controller = fake_identity(9001, 'controller-start')
    return j.append('WORKER_REGISTERED', event_id=f'register-{invocation}',
                    invocation_id=invocation, payload={
        'worker_process_identity': worker,
        'worker_parent_process_identity': controller,
        'launcher_process_identity': worker,
        'controller_process_identity': controller,
    })


def early_failure(j, invocation=INV1):
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id=f'create-{invocation}',
             invocation_id=invocation, payload=invocation_payload())
    register(j, invocation)
    return j.append('WORKER_FAILURE', event_id=f'failure-{invocation}',
                    invocation_id=invocation,
                    payload={'failure_class': 'PRE_RECONSTRUCTION_IMPORT_FAILURE'})


def authorization(prior_identity=None, **overrides):
    result = {
        'disposition_id': 'disposition-fixture-1',
        'operator_identity': 'fixture-operator',
        'authorization_sha256': H,
        'policy_sha256': H2,
        'successor_invocation_id': INV2,
        'prior_worker_process_identity': prior_identity or fake_identity(9002, 'invocation-1-start'),
        'prior_worker_exit_status': 'EXITED',
        'ownership_reconciliation_sha256': H3,
        'permit_validation_sha256': H4,
        'capacity_validation_sha256': H5,
        'source_validation_sha256': H,
        'binding_sha256': hashlib.sha256(json.dumps(
            context(), sort_keys=True, separators=(',', ':'), ensure_ascii=True
        ).encode('utf-8')).hexdigest(),
        'successor_worker_code_sha256': H2,
        'successor_interpreter_sha256': H3,
        'permit_valid': True,
        'capacity_valid': True,
        'source_bindings_valid': True,
        'no_conflicting_owner': True,
    }
    result.update(overrides)
    return result


def full_acceptance(j):
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    register(j)
    j.append('RECONSTRUCTION_ENTERED', event_id='entered-1', invocation_id=INV1)
    j.append('OUTPUTS_SEALED', event_id='sealed-1', invocation_id=INV1,
             payload={'archive_inventory_sha256': H5})
    j.append('PUBLICATION_INTENT', event_id='publish-intent-1', invocation_id=INV1)
    j.append('PUBLICATION_COMMITTED', event_id='published-1', invocation_id=INV1,
             payload={'publication_receipt_sha256': H})
    j.append('ACCEPTED', event_id='accepted-1', invocation_id=INV1,
             payload={'acceptance_receipt_sha256': H2, 'accounting_sha256': H3,
                      'checkpoint_generation': 4})


def test_live_construction_remains_disabled(tmp_path):
    with pytest.raises(PhaseJournalBlocked, match='LIVE_PHASE_JOURNAL_NOT_ENABLED'):
        journal(tmp_path, fixture_only=False)


def test_context_requires_exact_hashes_attempt_policy_and_binding(tmp_path):
    bad = context()
    bad['plan_sha256'] = 'not-a-hash'
    with pytest.raises(PhaseJournalBlocked, match='PHASE_CONTEXT_HASH_INVALID'):
        HistoricalExecutionPhaseJournal(tmp_path / 'bad.jsonl', bad, fixture_only=True)
    j = journal(tmp_path)
    changed = context()
    changed['source_binding_sha256'] = H5
    assert j.binding_matches(context())
    assert not j.binding_matches(changed)


def test_normal_phase_sequence_reaches_acceptance_and_is_hash_chained(tmp_path):
    j = journal(tmp_path)
    full_acceptance(j)
    records = j.read()
    assert [row['event_type'] for row in records] == [
        'ATTEMPT_RESERVED', 'WORKER_INVOCATION_CREATED', 'WORKER_REGISTERED',
        'RECONSTRUCTION_ENTERED', 'OUTPUTS_SEALED', 'PUBLICATION_INTENT',
        'PUBLICATION_COMMITTED', 'ACCEPTED',
    ]
    assert [row['sequence'] for row in records] == list(range(1, 9))
    assert records[-1]['context']['attempt_count'] == 1
    assert records[-1]['context']['max_attempts'] == 1
    assert records[-1]['context']['retry_dates'] == []


def test_first_event_must_be_attempt_reservation(tmp_path):
    j = journal(tmp_path)
    with pytest.raises(PhaseJournalBlocked, match='PHASE_FIRST_EVENT_NOT_ATTEMPT_RESERVED'):
        j.append('WORKER_INVOCATION_CREATED', event_id='create', invocation_id=INV1,
                 payload=invocation_payload())
    assert not j.path.exists()


def test_duplicate_event_is_idempotent_but_conflicting_reuse_rejected(tmp_path):
    j = journal(tmp_path)
    first = append_reserved(j)
    repeated = j.append('ATTEMPT_RESERVED', event_id='reserved-1', payload={
        'controller_process_identity': fake_identity(9001, 'controller-start'),
        'attempt_id': 'attempt-1', 'attempt_count': 1,
        'max_attempts': 1, 'retry_dates': [],
    })
    assert first == repeated
    with pytest.raises(PhaseJournalBlocked, match='PHASE_EVENT_ID_CONFLICT'):
        j.append('ATTEMPT_RESERVED', event_id='reserved-1', payload={'attempt_count': 2})


def test_same_attempt_reentry_requires_bound_disposition_and_preserves_attempt(tmp_path):
    j = journal(tmp_path)
    early_failure(j)
    j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='disposition-event-1',
             invocation_id=INV1, payload=authorization())
    j.append('WORKER_INVOCATION_CREATED', event_id='create-2', invocation_id=INV2,
             payload=invocation_payload())
    register(j, INV2, fake_identity(9003, 'invocation-2-start'))
    rows = j.read()
    assert sum(row['event_type'] == 'WORKER_INVOCATION_CREATED' for row in rows) == 2
    assert all(row['context']['attempt_id'] == 'attempt-1' for row in rows)
    assert all(row['context']['attempt_count'] == 1 for row in rows)
    assert all(row['context']['max_attempts'] == 1 for row in rows)
    assert all(row['context']['retry_dates'] == [] for row in rows)


@pytest.mark.parametrize('overrides, reason', [
    ({'permit_valid': False}, 'REENTRY_GOVERNANCE_PREFLIGHT_FAILED'),
    ({'capacity_valid': False}, 'REENTRY_GOVERNANCE_PREFLIGHT_FAILED'),
    ({'source_bindings_valid': False}, 'REENTRY_GOVERNANCE_PREFLIGHT_FAILED'),
    ({'no_conflicting_owner': False}, 'REENTRY_GOVERNANCE_PREFLIGHT_FAILED'),
    ({'prior_worker_exit_status': 'LIVE'}, 'PRIOR_WORKER_OWNERSHIP_UNRESOLVED'),
    ({'prior_worker_process_identity': fake_identity(9002, 'reused-pid-start')},
     'PRIOR_WORKER_OWNERSHIP_UNRESOLVED'),
    ({'authorization_sha256': 'bad'}, 'REENTRY_AUTHORIZATION_HASH_INVALID'),
    ({'binding_sha256': H5}, 'REENTRY_AUTHORIZATION_BINDING_MISMATCH'),
])
def test_reentry_rejects_failed_governance_evidence(tmp_path, overrides, reason):
    j = journal(tmp_path)
    early_failure(j)
    with pytest.raises(PhaseJournalBlocked, match=reason):
        j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='disposition-event-1',
                 invocation_id=INV1, payload=authorization(**overrides))


def test_reentry_rejected_after_reconstruction_entry_even_without_outputs(tmp_path):
    j = journal(tmp_path)
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    register(j)
    j.append('RECONSTRUCTION_ENTERED', event_id='entered-1', invocation_id=INV1)
    j.append('WORKER_FAILURE', event_id='failure-1', invocation_id=INV1,
             payload={'failure_class': 'DURING_RECONSTRUCTION'})
    with pytest.raises(PhaseJournalBlocked, match='REENTRY_PHASE_NOT_ELIGIBLE'):
        j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='disposition-event-1',
                 invocation_id=INV1, payload=authorization())


def test_missing_or_corrupt_phase_evidence_fails_closed(tmp_path):
    j = journal(tmp_path)
    assert j.read() == []  # empty means phase is unknown; it is not re-entry proof
    with pytest.raises(PhaseJournalBlocked, match='PHASE_FIRST_EVENT_NOT_ATTEMPT_RESERVED'):
        j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='disposition',
                 invocation_id=INV1, payload=authorization())
    append_reserved(j)
    with j.path.open('ab') as stream:
        stream.write(b'{"partial":')
    with pytest.raises(PhaseJournalBlocked, match='PHASE_JOURNAL_INCOMPLETE_TAIL'):
        j.read()


def test_corrupt_hash_and_context_tampering_fail_closed(tmp_path):
    j = journal(tmp_path)
    append_reserved(j)
    row = json.loads(j.path.read_text(encoding='utf-8').splitlines()[0])
    row['payload']['attempt_count'] = 99
    j.path.write_text(json.dumps(row) + '\n', encoding='utf-8')
    with pytest.raises(PhaseJournalBlocked, match='PHASE_JOURNAL_HASH_MISMATCH'):
        j.read()


def test_reentry_disposition_interruption_replays_same_receipt_without_duplicate(tmp_path):
    j = journal(tmp_path)
    early_failure(j)
    payload = authorization()
    first = j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='stable-disposition-op',
                     invocation_id=INV1, payload=payload)
    reopened = journal(tmp_path)
    retry = reopened.append('INVOCATION_REENTRY_AUTHORIZED', event_id='stable-disposition-op',
                            invocation_id=INV1, payload=payload)
    assert first == retry
    assert len(reopened.read()) == 5
    reopened.append('WORKER_INVOCATION_CREATED', event_id='create-2', invocation_id=INV2,
                    payload=invocation_payload())
    assert len(reopened.read()) == 6


def test_windows_subprocess_crash_after_disposition_commit_replays_same_operation(tmp_path):
    if os.name != 'nt':
        pytest.skip('Windows subprocess qualification')
    j = journal(tmp_path)
    early_failure(j)
    payload = authorization()
    script = tmp_path / 'fixture_disposition_crash.py'
    script.write_text(textwrap.dedent('''\
        import json, os, sys
        from signalforge.runtime.historical_execution_phase_journal_v100 import HistoricalExecutionPhaseJournal
        path, context_json, payload_json = sys.argv[1:]
        j = HistoricalExecutionPhaseJournal(path, json.loads(context_json), fixture_only=True)
        j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='crash-safe-disposition',
                 invocation_id='invocation-1', payload=json.loads(payload_json))
        os._exit(73)
    '''), encoding='utf-8')
    result = subprocess.run([str(_venv_python()), '-B', str(script), str(j.path),
                             json.dumps(context()), json.dumps(payload)], cwd=ROOT,
                            env=_child_environment(), capture_output=True, timeout=30)
    assert result.returncode == 73
    reopened = journal(tmp_path)
    committed = [row for row in reopened.read()
                 if row['event_type'] == 'INVOCATION_REENTRY_AUTHORIZED']
    assert len(committed) == 1
    retry = reopened.append('INVOCATION_REENTRY_AUTHORIZED',
                            event_id='crash-safe-disposition',
                            invocation_id=INV1, payload=payload)
    assert retry == committed[0]
    assert len(reopened.read()) == 5


def test_concurrent_windows_subprocess_duplicate_failure_is_single_append(tmp_path):
    if os.name != 'nt':
        pytest.skip('Windows process-lock qualification')
    j = journal(tmp_path)
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    register(j)
    script = tmp_path / 'fixture_append_failure.py'
    script.write_text(textwrap.dedent('''\
        import json, sys
        from signalforge.runtime.historical_execution_phase_journal_v100 import HistoricalExecutionPhaseJournal
        path, context_json = sys.argv[1:]
        j = HistoricalExecutionPhaseJournal(path, json.loads(context_json), fixture_only=True)
        j.append('WORKER_FAILURE', event_id='concurrent-identical-failure',
                 invocation_id='invocation-1', payload={'failure_class': 'FIXTURE_FAILURE'})
    '''), encoding='utf-8')
    command = [str(_venv_python()), '-B', str(script), str(j.path), json.dumps(context())]
    env = _child_environment()
    first = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    second = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out1, err1 = first.communicate(timeout=30)
    out2, err2 = second.communicate(timeout=30)
    assert first.returncode == second.returncode == 0, (out1, err1, out2, err2)
    events = [row for row in j.read() if row['event_id'] == 'concurrent-identical-failure']
    assert len(events) == 1


def test_only_one_successor_invocation_is_allowed(tmp_path):
    j = journal(tmp_path)
    early_failure(j)
    j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='disposition-1',
             invocation_id=INV1, payload=authorization())
    j.append('WORKER_INVOCATION_CREATED', event_id='create-2', invocation_id=INV2,
             payload=invocation_payload())
    register(j, INV2, fake_identity(9003, 'invocation-2-start'))
    j.append('WORKER_FAILURE', event_id='failure-2', invocation_id=INV2,
             payload={'failure_class': 'PRE_RECONSTRUCTION_IMPORT_FAILURE'})
    with pytest.raises(PhaseJournalBlocked, match='REENTRY_PHASE_NOT_ELIGIBLE'):
        j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='disposition-2',
                 invocation_id=INV2,
                 payload=authorization(fake_identity(9003, 'invocation-2-start'),
                                       successor_invocation_id='invocation-3'))


def test_successor_worker_code_must_match_disposition_binding(tmp_path):
    j = journal(tmp_path)
    early_failure(j)
    j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='disposition-1',
             invocation_id=INV1, payload=authorization(successor_worker_code_sha256=H5))
    with pytest.raises(PhaseJournalBlocked, match='SUCCESSOR_CODE_BINDING_MISMATCH'):
        j.append('WORKER_INVOCATION_CREATED', event_id='create-2', invocation_id=INV2,
                 payload=invocation_payload())


def test_publication_commit_interruption_can_finish_receipt_handoff(tmp_path):
    j = journal(tmp_path)
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    register(j)
    j.append('RECONSTRUCTION_ENTERED', event_id='entered-1', invocation_id=INV1)
    j.append('OUTPUTS_SEALED', event_id='sealed-1', invocation_id=INV1,
             payload={'archive_inventory_sha256': H5})
    j.append('PUBLICATION_INTENT', event_id='intent-1', invocation_id=INV1)
    j.append('PUBLICATION_COMMITTED', event_id='published-1', invocation_id=INV1,
             payload={'publication_receipt_sha256': H})
    j.append('INTERRUPTION', event_id='handoff-interrupted', invocation_id=INV1,
             payload={'failure_class': 'LEASE_HANDOFF_INTERRUPTION'})
    acceptance = {'acceptance_receipt_sha256': H2, 'accounting_sha256': H3,
                  'checkpoint_generation': 4}
    with pytest.raises(PhaseJournalBlocked, match='ACCEPTANCE_EVIDENCE_INVALID'):
        j.append('ACCEPTED', event_id='accepted-without-reconcile', invocation_id=INV1,
                 payload=acceptance)
    j.append('PUBLICATION_RECONCILIATION', event_id='reconciled-handoff',
             invocation_id=INV1, payload={
        **acceptance, 'reconciler_process_identity': fake_identity(9010, 'reconciler-start'),
    })
    j.append('ACCEPTED', event_id='accepted-after-reconcile', invocation_id=INV1,
             payload=acceptance)
    assert j.read()[-1]['event_type'] == 'ACCEPTED'


def _venv_python() -> Path:
    path = ROOT / '.venv' / 'Scripts' / 'python.exe'
    assert path.is_file(), 'repository .venv Python is required for Windows subprocess tests'
    return path


def _child_environment():
    env = os.environ.copy()
    env['PYTHONPATH'] = str(ROOT / 'src')
    return env


def test_actual_windows_subprocess_runs_full_fixture_lifecycle_and_pid_identity(tmp_path):
    if os.name != 'nt':
        pytest.skip('native Windows process-start identity is required')
    j = journal(tmp_path)
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    script = tmp_path / 'fixture_worker.py'
    script.write_text(textwrap.dedent('''\
        import json, os, sys, zstandard
        from signalforge.runtime.historical_execution_phase_journal_v100 import HistoricalExecutionPhaseJournal, native_process_identity
        path, context_json, invocation = sys.argv[1:]
        j = HistoricalExecutionPhaseJournal(path, json.loads(context_json), fixture_only=True)
        worker = native_process_identity()
        parent = native_process_identity(os.getppid())
        prefix = invocation.replace('-', '_')
        controller = native_process_identity(int(os.environ['SF_CONTROLLER_PID']))
        j.append('WORKER_REGISTERED', event_id=prefix + '-worker-registered', invocation_id=invocation,
                 payload={'worker_process_identity': worker,
                          'worker_parent_process_identity': parent,
                          'launcher_process_identity': parent,
                          'controller_process_identity': controller})
        print('READY ' + json.dumps({'identity': worker, 'zstandard': zstandard.__version__}), flush=True)
        if sys.stdin.readline().strip() != 'GO': raise SystemExit(4)
        j.append('RECONSTRUCTION_ENTERED', event_id=prefix + '-entered', invocation_id=invocation)
        j.append('OUTPUTS_SEALED', event_id=prefix + '-sealed', invocation_id=invocation,
                 payload={'archive_inventory_sha256': 'eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee'})
        j.append('PUBLICATION_INTENT', event_id=prefix + '-publication-intent', invocation_id=invocation)
        j.append('PUBLICATION_COMMITTED', event_id=prefix + '-published', invocation_id=invocation,
                 payload={'publication_receipt_sha256': 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'})
        j.append('ACCEPTED', event_id=prefix + '-accepted', invocation_id=invocation,
                 payload={'acceptance_receipt_sha256': 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
                          'accounting_sha256': 'cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc',
                          'checkpoint_generation': 4})
    '''), encoding='utf-8')
    proc = subprocess.Popen([str(_venv_python()), '-B', str(script), str(j.path),
                             json.dumps(context()), INV1], cwd=ROOT,
                            env={**_child_environment(), 'SF_CONTROLLER_PID': str(os.getpid())},
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding='utf-8')
    identity = None
    launcher_identity = None
    controller_identity = native_process_identity(os.getpid())
    line = proc.stdout.readline()
    if line.startswith('READY '):
        ready = json.loads(line.removeprefix('READY '))
        identity = ready['identity']
        launcher_identity = native_process_identity(proc.pid)
    assert proc.stdin is not None
    proc.stdin.write('GO\n')
    proc.stdin.flush()
    stdout, stderr = proc.communicate(timeout=30)
    assert proc.returncode == 0, (stdout, stderr)
    assert identity is not None and launcher_identity is not None
    assert ready['zstandard']
    if identity == launcher_identity:
        assert identity != controller_identity
    else:
        assert identity['pid'] != proc.pid
    events = [row['event_type'] for row in j.read()]
    assert events[-6:] == ['WORKER_REGISTERED', 'RECONSTRUCTION_ENTERED', 'OUTPUTS_SEALED',
                           'PUBLICATION_INTENT', 'PUBLICATION_COMMITTED', 'ACCEPTED']
    registration = j.read()[2]['payload']
    assert registration['worker_process_identity'] == identity
    assert registration['launcher_process_identity'] == (
        identity if identity == launcher_identity else launcher_identity
    )
    assert registration['controller_process_identity'] == controller_identity
    assert registration['worker_parent_process_identity'] == (
        controller_identity if identity == launcher_identity else launcher_identity
    )


def test_actual_venv_import_failure_is_recorded_before_reconstruction(tmp_path):
    if os.name != 'nt':
        pytest.skip('Windows subprocess qualification')
    j = journal(tmp_path)
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    script = tmp_path / 'fixture_import_failure.py'
    script.write_text(textwrap.dedent('''\
        import json, os
        from signalforge.runtime.historical_execution_phase_journal_v100 import HistoricalExecutionPhaseJournal, native_process_identity
        path, context_json, invocation = __import__('sys').argv[1:]
        j = HistoricalExecutionPhaseJournal(path, json.loads(context_json), fixture_only=True)
        prefix = invocation.replace('-', '_')
        j.append('WORKER_REGISTERED', event_id=prefix + '-registered', invocation_id=invocation,
                 payload={'worker_process_identity': native_process_identity(),
                          'worker_parent_process_identity': native_process_identity(os.getppid()),
                          'launcher_process_identity': native_process_identity(os.getppid()),
                          'controller_process_identity': native_process_identity(int(os.environ['SF_CONTROLLER_PID']))})
        try: __import__('signalforge_test_dependency_that_does_not_exist')
        except ModuleNotFoundError:
            j.append('WORKER_FAILURE', event_id=prefix + '-failed-import', invocation_id=invocation,
                     payload={'failure_class': 'PRE_RECONSTRUCTION_IMPORT_FAILURE'})
            raise SystemExit(2)
        j.append('RECONSTRUCTION_ENTERED', event_id='must-not-exist', invocation_id=invocation)
    '''), encoding='utf-8')
    result = subprocess.run([str(_venv_python()), '-B', str(script), str(j.path),
                             json.dumps(context()), INV1], cwd=ROOT,
                            env={**_child_environment(), 'SF_CONTROLLER_PID': str(os.getpid())},
                            capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert result.returncode == 2
    events = [row['event_type'] for row in j.read()]
    assert events[-1] == 'WORKER_FAILURE'
    assert 'RECONSTRUCTION_ENTERED' not in events


def test_interrupted_or_changed_worker_registration_fails_closed(tmp_path):
    j = journal(tmp_path)
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    with pytest.raises(PhaseJournalBlocked, match='WORKER_PROCESS_IDENTITY_INVALID'):
        j.append('WORKER_REGISTERED', event_id='register-bad', invocation_id=INV1,
                 payload={'worker_process_identity': {'pid': 1},
                          'worker_parent_process_identity': fake_identity(9001, 'controller-start'),
                          'launcher_process_identity': fake_identity(9002, 'launcher-start'),
                          'controller_process_identity': fake_identity(9001, 'controller-start')})


def test_worker_parent_launcher_controller_chain_mismatch_fails_closed(tmp_path):
    j = journal(tmp_path)
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    with pytest.raises(PhaseJournalBlocked, match='WORKER_PROCESS_CHAIN_MISMATCH'):
        j.append('WORKER_REGISTERED', event_id='register-mismatch', invocation_id=INV1,
                 payload={'worker_process_identity': fake_identity(9002, 'worker-start'),
                          'worker_parent_process_identity': fake_identity(9004, 'wrong-parent'),
                          'launcher_process_identity': fake_identity(9003, 'launcher-start'),
                          'controller_process_identity': fake_identity(9001, 'controller-start')})


def test_batch_boundary_requires_new_batch_and_permit_binding(tmp_path):
    j = journal(tmp_path)
    full_acceptance(j)
    successor_context = context()
    successor_context['batch_id'] = 'fixture-batch-0002'
    successor_context['attempt_id'] = 'attempt-batch-2'
    successor_context['permit_sha256'] = H5
    successor = HistoricalExecutionPhaseJournal(
        tmp_path / 'batch-0002-phase.jsonl', successor_context, fixture_only=True
    )
    with pytest.raises(PhaseJournalBlocked, match='PHASE_JOURNAL_CONTEXT_MISMATCH'):
        HistoricalExecutionPhaseJournal(j.path, successor_context, fixture_only=True).read()
    successor.append('ATTEMPT_RESERVED', event_id='batch-2-reserved', payload={
        'controller_process_identity': fake_identity(9001, 'controller-start'),
        'attempt_id': 'attempt-batch-2', 'attempt_count': 1,
        'max_attempts': 1, 'retry_dates': [],
    })
    assert successor.read()[0]['context']['permit_sha256'] == H5


def test_actual_venv_subprocess_performs_authorized_same_attempt_reentry(tmp_path):
    if os.name != 'nt':
        pytest.skip('Windows subprocess qualification')
    j = journal(tmp_path)
    append_reserved(j)
    j.append('WORKER_INVOCATION_CREATED', event_id='create-1', invocation_id=INV1,
             payload=invocation_payload())
    script = tmp_path / 'fixture_reentry_worker.py'
    script.write_text(textwrap.dedent('''\
        import json, os, sys
        from signalforge.runtime.historical_execution_phase_journal_v100 import HistoricalExecutionPhaseJournal, native_process_identity
        path, context_json, invocation, mode = sys.argv[1:]
        j = HistoricalExecutionPhaseJournal(path, json.loads(context_json), fixture_only=True)
        worker, parent = native_process_identity(), native_process_identity(os.getppid())
        controller = native_process_identity(int(os.environ['SF_CONTROLLER_PID']))
        prefix = invocation.replace('-', '_')
        j.append('WORKER_REGISTERED', event_id=prefix + '-registered', invocation_id=invocation,
                 payload={'worker_process_identity': worker, 'worker_parent_process_identity': parent,
                          'launcher_process_identity': parent, 'controller_process_identity': controller})
        if mode == 'import-failure':
            try: __import__('signalforge_fixture_missing_dependency')
            except ModuleNotFoundError:
                j.append('WORKER_FAILURE', event_id=prefix + '-failed', invocation_id=invocation,
                         payload={'failure_class': 'PRE_RECONSTRUCTION_IMPORT_FAILURE'})
                raise SystemExit(2)
        import zstandard
        j.append('RECONSTRUCTION_ENTERED', event_id=prefix + '-entered', invocation_id=invocation)
        j.append('OUTPUTS_SEALED', event_id=prefix + '-sealed', invocation_id=invocation,
                 payload={'archive_inventory_sha256': 'eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee'})
        j.append('PUBLICATION_INTENT', event_id=prefix + '-intent', invocation_id=invocation)
        j.append('PUBLICATION_COMMITTED', event_id=prefix + '-published', invocation_id=invocation,
                 payload={'publication_receipt_sha256': 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'})
        j.append('ACCEPTED', event_id=prefix + '-accepted', invocation_id=invocation,
                 payload={'acceptance_receipt_sha256': 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
                          'accounting_sha256': 'cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc',
                          'checkpoint_generation': 4})
        print(json.dumps({'pid': worker['pid'], 'zstandard': zstandard.__version__}), flush=True)
    '''), encoding='utf-8')
    env = {**_child_environment(), 'SF_CONTROLLER_PID': str(os.getpid())}
    failed = subprocess.run([str(_venv_python()), '-B', str(script), str(j.path),
                             json.dumps(context()), INV1, 'import-failure'],
                            cwd=ROOT, env=env, capture_output=True, text=True,
                            encoding='utf-8', timeout=30)
    assert failed.returncode == 2
    first_registration = next(row for row in j.read()
                              if row['event_type'] == 'WORKER_REGISTERED')
    prior_identity = first_registration['payload']['worker_process_identity']
    j.append('INVOCATION_REENTRY_AUTHORIZED', event_id='disposition-reentry-1',
             invocation_id=INV1,
             payload=authorization(prior_worker_process_identity=prior_identity))
    j.append('WORKER_INVOCATION_CREATED', event_id='create-2', invocation_id=INV2,
             payload=invocation_payload())
    completed = subprocess.run([str(_venv_python()), '-B', str(script), str(j.path),
                                json.dumps(context()), INV2, 'success'],
                               cwd=ROOT, env=env, capture_output=True, text=True,
                               encoding='utf-8', timeout=30)
    assert completed.returncode == 0, completed.stderr
    output = json.loads(completed.stdout.splitlines()[-1])
    assert output['zstandard']
    records = j.read()
    assert records[-1]['event_type'] == 'ACCEPTED'
    assert {row['context']['attempt_id'] for row in records} == {'attempt-1'}
    assert {row['context']['attempt_count'] for row in records} == {1}
