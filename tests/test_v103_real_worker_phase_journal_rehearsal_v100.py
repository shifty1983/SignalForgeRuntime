"""Real v103 worker CLI rehearsal with a fixture-only pre-write boundary trap.

The parent calls the original controller main/BatchController/fresh_worker.
The child wrapper then calls the original worker CLI, registration method,
lifecycle constructor, and (post-entry case) reconstruct_once() itself.  The
only intercepted operation is the first date-owned governed_mkdir call; it
records the phase event and raises before creating the directory.  No historic
calculation or live governance root is used.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import uuid
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / '.phase_journal_fixture_root'
PYTHON = ROOT / '.venv' / 'Scripts' / 'python.exe'
sys.path[:0] = [str(ROOT), str(ROOT / 'src'), str(ROOT / 'tests')]

import test_capacity_capped_production_batch_v100 as controller_fixture  # noqa: E402
from signalforge.runtime.historical_execution_phase_journal_v100 import (  # noqa: E402
    HistoricalExecutionPhaseJournal,
    native_process_identity,
)
from signalforge.runtime.storage_governance_v100 import digest, sha  # noqa: E402


def _h(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _wrapper_source():
    return r'''import json, os, sys, traceback, uuid
from pathlib import Path
import zstandard
ROOT=Path(os.environ['SF_PHASE_ROOT']).resolve()
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from signalforge.runtime.historical_execution_phase_journal_v100 import HistoricalExecutionPhaseJournal, native_process_identity
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance as NativeGovernance
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
wrapper=Path(sys.argv[0]).resolve()
mode=os.environ['SF_PHASE_MODE']; state=Path(os.environ['SF_PHASE_STATE'])
journal_path=Path(os.environ['SF_PHASE_JOURNAL']); context=json.loads(os.environ['SF_PHASE_CONTEXT'])
invocation=os.environ['SF_PHASE_INVOCATION']
j=HistoricalExecutionPhaseJournal(journal_path,context,fixture_only=True)
batch.ROOT=ROOT; batch.OUT=Path(os.environ['SF_PHASE_OUT']).resolve(); batch.__file__=str(wrapper)
batch.state_governance=lambda: NativeGovernance(state,fixture_mode=True)
batch.qualification=lambda _date:('valuation_stage08_12.jsonl',)
batch.terminal=lambda _m,_failure=None: 1
batch.validated.producer=lambda _permit:{'path':'synthetic/accepted','version':'v100','sha256':'1'*64,'configuration_sha256':'2'*64}
batch.base.GovernedRecoveryLifecycle.frozen_selection=staticmethod(
    lambda date,_permit:{'decision_date':date,'binding':{'producer_configuration_group':'fixture'}})
Native= batch.ProductionVolumeGovernance
def fixture_governance(path):
    g=Native(path,fixture_mode=True)
    attach=g.attach_worker
    def attached(lease):
        attach(lease)
        worker=native_process_identity(); parent=native_process_identity(os.getppid())
        controller=j.read()[0]['payload']['controller_process_identity']
        assert native_process_identity(controller['pid']) == controller
        j.append('WORKER_REGISTERED',event_id='registered-'+uuid.uuid4().hex,
          invocation_id=invocation,payload={'worker_process_identity':worker,
          'worker_parent_process_identity':parent,'launcher_process_identity':parent,
          'controller_process_identity':controller,'python_executable':sys.executable,
          'zstandard_version':zstandard.__version__,'zstandard_module':str(Path(zstandard.__file__).resolve())})
    g.attach_worker=attached
    if mode=='after-entry':
        mkdir=g.governed_mkdir
        def stop_before_first_date_write(lease,path):
            j.append('RECONSTRUCTION_ENTERED',event_id='entry-'+uuid.uuid4().hex,
              invocation_id=invocation,payload={'worker_process_identity':native_process_identity(),
              'entry_boundary':'ProductionRecoveryLifecycle.reconstruct_once.before_governed_mkdir'})
            raise RuntimeError('FIXTURE_STOP_BEFORE_DATE_OWNED_MKDIR')
        g.governed_mkdir=stop_before_first_date_write
    return g
batch.ProductionVolumeGovernance=fixture_governance
Lifecycle=batch.DateOwnedScratchRecoveryLifecycle
def fixture_lifecycle(*args,**kwargs):
    # The real worker omits this keyword and production defaults to False.
    # Isolated storage requires the constructor's explicit fixture mode.
    kwargs['fixture_mode']=True
    life=Lifecycle(*args,**kwargs)
    if mode=='after-entry':
        # Test-only pass through the fixture guard; the first governed write is
        # intercepted before the underlying filesystem/storage operation.
        life.fixture=False
    return life
batch.DateOwnedScratchRecoveryLifecycle=fixture_lifecycle
try:
    code=batch.main()
    raise SystemExit(code)
except BaseException as error:
    j.append('WORKER_FAILURE',event_id='worker-failure-'+uuid.uuid4().hex,
      invocation_id=invocation,payload={'failure_class':type(error).__name__+':'+str(error)[:300]})
    print('FIXTURE_WORKER_ERROR '+type(error).__name__+': '+str(error),file=sys.stderr,flush=True)
    traceback.print_exc()
    raise SystemExit(71)
'''


def _setup_case(tmp_path, mode):
    FIXTURES.mkdir(parents=True, exist_ok=True)
    evidence = ROOT / 'artifacts' / 'current_run' / ('.phase-journal-real-worker-' + uuid.uuid4().hex)
    evidence.mkdir(parents=True, exist_ok=True)
    controller_fixture.EVIDENCE = evidence
    case = controller_fixture.ControllerTests('test_two_dates_and_idempotent_complete_resume')
    case.setUp()

    wrapper = FIXTURES / ('real_worker_' + uuid.uuid4().hex + '.py')
    wrapper.write_text(_wrapper_source(), encoding='utf-8')
    out = FIXTURES / ('real_worker_out_' + uuid.uuid4().hex)
    batches = out / 'batches' / 'phase_fixture'
    batches.mkdir(parents=True)
    date = '2021-08-12'
    permit = dict(case.m['plan']['permit'])
    permit['dates'] = [date]
    permit['date_caps'] = {date: controller_fixture.b.DATE_CAP}
    permit['controller_sha256'] = sha(wrapper)
    permit['batch_id'] = 'phase-fixture-batch-0001'
    permit_sha = digest(permit)
    with case.g.transaction() as state:
        lease = state['leases'][case.lease]
        lease.update(active_date=None,status='ADMITTED',dates={},workers=[],permit=permit,
                     permit_sha256=permit_sha)
    plan = dict(case.m['plan'])
    plan.update(permit=permit,permit_sha256=permit_sha,dates=[date],source_pins={},
                batch_id='phase-fixture-batch-0001')
    manifest = {'plan':plan,'plan_sha256':digest(plan),'lease':case.lease,
                'phase':'PREFLIGHT_READY','blockers':[],'completed':{},'recovery_executed':False}
    manifest_path = batches / 'batch_manifest.json'
    controller_fixture.b.save_manifest(manifest_path,manifest,
        free_provider=lambda:case.fx.free[0])

    invocation='invocation-'+uuid.uuid4().hex
    journal_path=FIXTURES / ('real_worker_'+uuid.uuid4().hex+'.jsonl')
    context={
      'continuation_id':'fixture-real-v103','batch_id':plan['batch_id'],'lease_id':case.lease,
      'decision_date':date,'attempt_id':'pending-reservation','attempt_count':1,
      'max_attempts':permit['max_attempts'],'retry_dates':permit['retry_dates'],
      'plan_sha256':manifest['plan_sha256'],'batch_plan_sha256':digest(plan),
      'source_binding_sha256':digest(plan['source_pins']),'permit_sha256':permit_sha,
      'checkpoint_generation':0,
    }
    env={
      'SF_PHASE_ROOT':str(ROOT),'SF_PHASE_MODE':mode,'SF_PHASE_STATE':str(case.g.root),
      'SF_PHASE_OUT':str(out),'SF_PHASE_JOURNAL':str(journal_path),
      'SF_PHASE_INVOCATION':invocation,'SF_PHASE_CONTEXT':json.dumps(context),
    }
    return case,evidence,wrapper,out,manifest_path,manifest,journal_path,context,invocation,env


@pytest.mark.parametrize(('mode','entered'), [('before-entry',False),('after-entry',True)])
def test_actual_v103_main_fresh_worker_cli_and_lifecycle_boundary(mode, entered):
    assert Path(sys.executable).resolve() == PYTHON.resolve()
    case,evidence,wrapper,out,manifest_path,manifest,journal_path,context,invocation,env = _setup_case(None,mode)
    journal=None
    try:
        # Actual controller process is this .venv process. Record reservation
        # immediately after the real storage transaction commits.
        native_identity=native_process_identity()
        original_reserve=case.g.reserve_date
        def reserve(lease,date,*,retry=False):
            attempt=original_reserve(lease,date,retry=retry)
            context['attempt_id']=attempt
            nonlocal journal
            journal=HistoricalExecutionPhaseJournal(journal_path,context,fixture_only=True)
            journal.append('ATTEMPT_RESERVED',event_id='reserved-'+attempt,payload={
              'attempt_id':attempt,'attempt_count':1,'max_attempts':context['max_attempts'],
              'retry_dates':context['retry_dates'],'controller_process_identity':native_process_identity()})
            env['SF_PHASE_CONTEXT']=json.dumps(context)
            os.environ['SF_PHASE_CONTEXT']=env['SF_PHASE_CONTEXT']
            return attempt
        case.g.reserve_date=reserve
        original_fresh=controller_fixture.b.fresh_worker
        def observed_fresh(g,lease,date,path):
            attempt=g.snapshot()['leases'][lease]['dates'][date]['attempt_id']
            command=[sys.executable,'-B',str(wrapper),'--worker','--batch',str(path),
                     '--state',str(g.root),'--lease',lease,'--date',date]
            journal.append('WORKER_INVOCATION_CREATED',event_id='invoke-'+attempt,
              invocation_id=invocation,payload={'worker_code_sha256':sha(Path(controller_fixture.b.__file__).resolve()),
              'interpreter_sha256':sha(Path(sys.executable)),
              'command_sha256':_h(json.dumps([str(x) for x in command],separators=(',',':')))})
            return original_fresh(g,lease,date,path)

        original_argv=sys.argv
        original_env=os.environ.copy()
        try:
            os.environ.update(env)
            sys.argv=[str(wrapper),'--execute','--batch',str(manifest_path),
                      '--plan-sha256',manifest['plan_sha256']]
            with patch.object(controller_fixture.b,'OUT',out), \
                 patch.object(controller_fixture.b,'ROOT',ROOT), \
                 patch.object(controller_fixture.b,'__file__',str(wrapper)), \
                 patch.object(controller_fixture.b,'state_governance',lambda:case.g), \
                 patch.object(controller_fixture.b,'qualification',side_effect=lambda _d:('valuation_stage08_12.jsonl',)), \
                 patch.object(controller_fixture.b,'terminal',side_effect=lambda _m,_e=None:1), \
                 patch.object(controller_fixture.b,'fresh_worker',observed_fresh):
                result=controller_fixture.b.main()
        finally:
            sys.argv=original_argv
            os.environ.clear();os.environ.update(original_env)

        assert result == 1
        assert journal is not None
        records=journal.read()
        events=[row['event_type'] for row in records]
        assert events[:3] == ['ATTEMPT_RESERVED','WORKER_INVOCATION_CREATED','WORKER_REGISTERED']
        assert ('RECONSTRUCTION_ENTERED' in events) is entered
        assert events[-1] == 'WORKER_FAILURE'
        registration=records[2]['payload']
        assert registration['worker_process_identity'] != registration['launcher_process_identity']
        assert registration['worker_parent_process_identity'] == registration['launcher_process_identity']
        assert registration['controller_process_identity'] != registration['worker_process_identity']
        assert Path(registration['python_executable']).resolve() == PYTHON.resolve()
        assert Path(registration['zstandard_module']).resolve().is_relative_to((ROOT/'.venv').resolve())
        assert Path(sys.executable).resolve() == PYTHON.resolve()
        assert controller_fixture.b.load_manifest(manifest_path)['phase'] == 'FAILED_BLOCKED'
        live=case.g.snapshot()['leases'][case.lease]
        assert live['status'] == 'FAILED_BLOCKED'
        assert len(live['workers']) == 1
        assert live['workers'][0]['pid'] == registration['worker_process_identity']['pid']
        assert str(live['workers'][0]['start']) == registration['worker_process_identity']['start_identity']
        assert live['dates']['2021-08-12']['attempts'] == 1
        assert live['permit']['retry_dates'] == []
        assert live['publication'] is None
        assert not live['accounting'].get('2021-08-12')
        ledger_path=Path(live['owned_root'])/'recovery_ledger_v100.json'
        ledger=json.loads(ledger_path.read_text()) if ledger_path.exists() else {'dates':{}}
        assert '2021-08-12' not in ledger['dates']
        attempt_dir=Path(live['owned_root'])/'.work'/'2021-08-12'/live['dates']['2021-08-12']['attempt_id']
        assert not attempt_dir.exists()
        if entered:
            assert records[3]['payload']['entry_boundary'].endswith('before_governed_mkdir')
        else:
            assert 'REAL_FROZEN_WORKER_REQUIRED' in records[-1]['payload']['failure_class']
        print('REAL_V103_REHEARSAL '+json.dumps({
            'mode':mode,'events':events,'journal_sha256':sha(journal_path),
            'worker_identity':registration['worker_process_identity'],
            'launcher_identity':registration['launcher_process_identity'],
            'controller_identity':registration['controller_process_identity'],
            'python_executable':registration['python_executable'],
            'zstandard_version':registration['zstandard_version'],
            'failure':records[-1]['payload']['failure_class'],
            'controller_exit':result,'lease_state':live['status'],
        },sort_keys=True),flush=True)
    finally:
        if journal_path.exists():
            # Keep journal bytes until all assertions above have read them;
            # this test owns this fixture file and removes it during teardown.
            journal_path.unlink(missing_ok=True)
            journal_path.with_suffix(journal_path.suffix+'.lock').unlink(missing_ok=True)
        shutil.rmtree(case.fx.root,ignore_errors=True)
        shutil.rmtree(evidence,ignore_errors=True)
        shutil.rmtree(out,ignore_errors=True)
        wrapper.unlink(missing_ok=True)
