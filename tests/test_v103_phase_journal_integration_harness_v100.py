"""Fixture-only phase observation around the real v103 batch controller.

This harness exercises BatchController.execute and ProductionVolumeGovernance
with their existing fixture injection points.  The worker-side reconstruction
boundary is an explicit no-op test stub; historical engines are never called.
No production controller or lifecycle source is changed by this harness.
"""
from __future__ import annotations

import hashlib
import json
import os
import copy
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src'), str(ROOT / 'tests')]

import test_capacity_capped_production_batch_v100 as controller_fixture  # noqa: E402
from signalforge.runtime.historical_execution_phase_journal_v100 import (  # noqa: E402
    HistoricalExecutionPhaseJournal,
    native_process_identity,
)
from signalforge.runtime.storage_governance_v100 import digest, sha  # noqa: E402


FIXTURE_ROOT = ROOT / 'tests' / '.phase_journal_fixture_root'
PYTHON = ROOT / '.venv' / 'Scripts' / 'python.exe'
H = lambda value: hashlib.sha256(value.encode('utf-8')).hexdigest()


def _process_identity(identity):
    return {'pid': identity['pid'], 'start_identity': str(identity['start'])}


def _new_journal(case, date):
    live = case.g.snapshot()['leases'][case.lease]
    attempt = live['dates'][date]
    context = {
        'continuation_id': 'fixture-v103-controller',
        'batch_id': case.m['plan'].get('batch_id', 'fixture-batch-0001'),
        'lease_id': case.lease,
        'decision_date': date,
        'attempt_id': attempt['attempt_id'],
        'attempt_count': attempt['attempts'],
        'max_attempts': live['permit']['max_attempts'],
        'retry_dates': live['permit']['retry_dates'],
        'plan_sha256': case.m['plan_sha256'],
        'batch_plan_sha256': digest(case.m['plan']),
        'source_binding_sha256': H('fixture-source-bindings'),
        'permit_sha256': case.m['plan']['permit_sha256'],
        'checkpoint_generation': 0,
    }
    path = FIXTURE_ROOT / ('v103-' + uuid.uuid4().hex + '.jsonl')
    journal = HistoricalExecutionPhaseJournal(path, context, fixture_only=True)
    owner = native_process_identity()
    journal.append('ATTEMPT_RESERVED', event_id='reserved-' + attempt['attempt_id'], payload={
        'attempt_id': attempt['attempt_id'], 'attempt_count': attempt['attempts'],
        'max_attempts': live['permit']['max_attempts'],
        'retry_dates': live['permit']['retry_dates'],
        'controller_process_identity': owner,
    })
    return journal, path, owner


def _worker_script():
    return r'''
import json, os, sys
from pathlib import Path
ROOT, SRC = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(ROOT), str(SRC)]
from signalforge.runtime.historical_execution_phase_journal_v100 import HistoricalExecutionPhaseJournal, native_process_identity
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import ProductionRecoveryLifecycle
state, lease, date, journal_path, identity_json, mode = sys.argv[3:]
identity = json.loads(identity_json)
context = identity['journal_context']
j = HistoricalExecutionPhaseJournal(journal_path, context, fixture_only=True)
g = ProductionVolumeGovernance(state, fixture_mode=True)
g.attach_worker(lease)
worker = native_process_identity()
parent = native_process_identity(os.getppid())
j.append('WORKER_REGISTERED', event_id='registered-' + context['attempt_id'],
         invocation_id='invocation-' + context['attempt_id'], payload={
  'worker_process_identity': worker, 'worker_parent_process_identity': parent,
  'launcher_process_identity': worker, 'controller_process_identity': parent})
if mode == 'before-entry':
  j.append('WORKER_FAILURE', event_id='failed-' + context['attempt_id'],
           invocation_id='invocation-' + context['attempt_id'],
           payload={'failure_class':'FIXTURE_IMPORT_FAILURE_BEFORE_RECONSTRUCTION'})
  raise SystemExit(23)
# This is the fixture-only stand-in for the approved future write-ahead hook.
# It intentionally does not call reconstruct_once or any historical engine.
j.append('RECONSTRUCTION_ENTERED', event_id='entered-' + context['attempt_id'],
         invocation_id='invocation-' + context['attempt_id'], payload={
  'worker_process_identity': worker, 'entry_boundary':'fixture_noop_reconstruction_stub'})
if mode == 'after-entry':
  j.append('WORKER_FAILURE', event_id='failed-' + context['attempt_id'],
           invocation_id='invocation-' + context['attempt_id'],
           payload={'failure_class':'FIXTURE_FAILURE_AFTER_RECONSTRUCTION_BOUNDARY'})
  raise SystemExit(24)
g = ProductionVolumeGovernance(state, fixture_mode=True)
l = g.snapshot()['leases'][lease]
attempt = l['dates'][date]['attempt_id']
life = ProductionRecoveryLifecycle(g, lease, {'path':'synthetic/accepted','version':'v100',
  'sha256':'1'*64,'configuration_sha256':'2'*64}, fixture_mode=True,
  selection={'decision_date':date,'binding':{'producer_configuration_group':'fixture'}},
  batch_inventory=l['permit']['batch_inventory'])
marker = Path(l['owned_root'])/'.work'/date/attempt/'worker_result_production_v100.json'
g.governed_mkdir(lease, marker.parent)
aid = life.declare(marker, cap=1024**2, phase_role='EVIDENCE')
value = {'decision_date':date, 'execution_mode':batch.MODE, 'core_sha256':batch.base.CORE_SHA,
  'manifest_sha256':batch.base.MANIFEST_SHA, 'second_replay_executed':False,
  'batch_inventory':l['permit']['batch_inventory'], 'result':{'fixture_only':True}}
with g.governed_open(lease, aid) as stream:
  stream.write(json.dumps(value,sort_keys=True,separators=(',',':')).encode('utf-8'))
'''


class Harness:
    def setup(self):
        FIXTURE_ROOT.mkdir(parents=True, exist_ok=True)
        self.evidence_root = ROOT / 'artifacts' / 'current_run' / ('.phase-journal-harness-' + uuid.uuid4().hex)
        self.evidence_root.mkdir(parents=True, exist_ok=True)
        controller_fixture.EVIDENCE = self.evidence_root
        controller_fixture.EVIDENCE.mkdir(parents=True, exist_ok=True)
        self.case = controller_fixture.ControllerTests('test_two_dates_and_idempotent_complete_resume')
        self.case.setUp()
        self.case.m['plan']['batch_id'] = 'fixture-batch-0001'
        self.case.m['plan_sha256'] = digest(self.case.m['plan'])
        # Gate 536's accepted owner pin is intentionally not rewritten.  The
        # controller preflight gets a deterministic fixture qualification here.
        self.qualification_patch = patch.object(controller_fixture.b, 'qualification',
                                                side_effect=lambda _date: ('valuation_stage08_12.jsonl',))
        self.qualification_patch.start()
        self.original_life = self.case.life
        self.journal = None
        self.journal_path = None
        self.journals = []
        self.mode = 'success'
        self.case.controller.worker_runner = self.run_worker
        self.case.controller.life_factory = self.lifecycle

    def teardown(self):
        self.qualification_patch.stop()
        self.case.fx.tearDown() if hasattr(self.case.fx, 'tearDown') else None
        shutil.rmtree(self.case.fx.root, ignore_errors=True)
        shutil.rmtree(self.evidence_root, ignore_errors=True)

    def lifecycle(self, *args, **kwargs):
        life = self.original_life(*args, **kwargs)
        original_accept = life.accept_production_date

        def accept(result, attempt, *, reader_validator, inject):
            original_publish = life.publish
            records = []
            original_archive = life.archive

            def archive(*archive_args, **archive_kwargs):
                value = original_archive(*archive_args, **archive_kwargs)
                records.append(value[0])
                return value

            life.archive = archive

            def publish(staging, accepted, date, **publish_kwargs):
                inventory = digest(records)
                self.journal.append('OUTPUTS_SEALED', event_id='sealed-' + date,
                    invocation_id='invocation-' + self.case.g.snapshot()['leases'][self.case.lease]['dates'][date]['attempt_id'],
                    payload={'archive_inventory_sha256':inventory})
                self.journal.append('PUBLICATION_INTENT', event_id='publication-intent-' + date,
                    invocation_id='invocation-' + self.case.g.snapshot()['leases'][self.case.lease]['dates'][date]['attempt_id'],
                    payload={'archive_inventory_sha256':inventory})
                result = original_publish(staging, accepted, date, **publish_kwargs)
                receipt = sha(Path(accepted) / 'acceptance_receipt.json')
                self.journal.append('PUBLICATION_COMMITTED', event_id='publication-committed-' + date,
                    invocation_id='invocation-' + self.case.g.snapshot()['leases'][self.case.lease]['dates'][date]['attempt_id'],
                    payload={'publication_receipt_sha256':receipt})
                return result

            life.publish = publish
            accepted_result = original_accept(result, attempt, reader_validator=reader_validator, inject=inject)
            live = self.case.g.snapshot()['leases'][self.case.lease]
            receipt = live['publication']['receipt_sha256']
            accounting = digest(live['accounting'][self.case.fx.date])
            ledger = json.loads(life.ledger.read_text(encoding='utf-8'))
            generation = ledger.get('generation', 1)
            self.journal.append('ACCEPTED', event_id='accepted-' + self.case.fx.date,
                invocation_id='invocation-' + live['dates'][self.case.fx.date]['attempt_id'],
                payload={'acceptance_receipt_sha256':receipt,'accounting_sha256':accounting,
                         'checkpoint_generation':generation})
            return accepted_result

        life.accept_production_date = accept
        return life

    def run_worker(self, g, lease, date, manifest):
        self.journal, self.journal_path, controller = _new_journal(self.case, date)
        self.journals.append(self.journal)
        self.controller_identity = controller
        invocation = 'invocation-' + g.snapshot()['leases'][lease]['dates'][date]['attempt_id']
        command_material = [str(PYTHON), '-B', '-c', 'phase-journal-fixture-worker']
        command_payload = {
            'worker_code_sha256': H(_worker_script()),
            'interpreter_sha256': sha(PYTHON),
            'command_sha256': H(json.dumps(command_material, separators=(',',':'))),
        }
        # Bind invocation before launching the child. Registration is appended by
        # the child after the original fixture storage attach_worker transaction.
        self.journal.append('WORKER_INVOCATION_CREATED', event_id='invocation-created-' + g.snapshot()['leases'][lease]['dates'][date]['attempt_id'],
            invocation_id=invocation, payload=command_payload)
        identity = {'journal_context': self.journal.context, 'bindings':command_payload}
        args = [str(PYTHON), '-B', '-c', _worker_script(), str(ROOT), str(ROOT/'src'),
                str(g.root), lease, date, str(self.journal_path), json.dumps(identity), self.mode]
        process = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=30)
        if process.returncode:
            raise RuntimeError('FIXTURE_WORKER_EXIT:' + str(process.returncode) + ':' + process.stderr[-2000:])
        return {'fixture_worker':True,'historical_reconstruction_executed':False}


@pytest.mark.parametrize('mode,expected_entry', [
    ('before-entry', False), ('after-entry', True), ('success', True),
])
def test_original_v103_controller_and_storage_phase_harness(mode, expected_entry):
    h = Harness()
    h.setup()
    try:
        h.mode = mode
        if mode != 'success':
            with pytest.raises(RuntimeError, match='FIXTURE_WORKER_EXIT'):
                h.case.controller.execute(h.case.m['plan_sha256'])
            events = [row['event_type'] for row in h.journal.read()]
            assert ('RECONSTRUCTION_ENTERED' in events) is expected_entry
            assert events[-1] == 'WORKER_FAILURE'
            assert h.case.g.snapshot()['leases'][h.case.lease]['dates']['2021-08-12']['attempts'] == 1
            assert h.case.g.snapshot()['leases'][h.case.lease]['permit']['retry_dates'] == []
            return

        h.case.controller.execute(h.case.m['plan_sha256'])
        expected = [
            'ATTEMPT_RESERVED','WORKER_INVOCATION_CREATED','WORKER_REGISTERED',
            'RECONSTRUCTION_ENTERED','OUTPUTS_SEALED','PUBLICATION_INTENT',
            'PUBLICATION_COMMITTED','ACCEPTED',
        ]
        assert len(h.journals) == 2
        for journal in h.journals:
            rows = journal.read()
            assert [row['event_type'] for row in rows] == expected
            registration = rows[2]['payload']
            assert registration['worker_process_identity'] != registration['controller_process_identity']
            assert registration['worker_parent_process_identity'] == registration['controller_process_identity']
            assert registration['launcher_process_identity'] == registration['worker_process_identity']
        first_lease = h.case.lease
        assert h.case.m['phase'] == 'COMPLETE'
        assert h.case.m['completed']['2021-08-12']['receipt_sha256'] == \
               h.case.g.snapshot()['leases'][first_lease]['accounting']['2021-08-12']['receipt_sha256']
        assert h.case.g.snapshot()['leases'][first_lease]['dates']['2021-08-12']['attempts'] == 1
        assert h.case.g.snapshot()['leases'][first_lease]['permit']['retry_dates'] == []

        # Close batch 0001, admit batch 0002 through the same original storage
        # governance API, and run it through a fresh original BatchController.
        second_date = '2025-08-19'
        permit = copy.deepcopy(h.case.m['plan']['permit'])
        permit.update(batch_id='fixture-batch-0002', run_id=uuid.uuid4().hex,
                      dates=[second_date], date_caps={second_date:controller_fixture.b.DATE_CAP})
        lease2 = h.case.g.admit_batch(permit, accepted_permit_sha256=digest(permit),
                                      owned_root=h.case.fx.root/'run_batch2', peak_cap=controller_fixture.b.PEAK_CAP)
        plan2 = {'permit':permit,'permit_sha256':digest(permit),'dates':[second_date],
                 'whole_history_authorized':False,'source_pins':[],
                 'owned_root':str(h.case.fx.root/'run_batch2'),'batch_id':'fixture-batch-0002'}
        # Controller accepts a mapping for source pins, including the empty map.
        plan2['source_pins'] = {}
        manifest2 = {'plan':plan2,'plan_sha256':digest(plan2),'lease':lease2,
                     'phase':'PREFLIGHT_READY','blockers':[],'completed':{},'recovery_executed':False}
        h.case.lease, h.case.m = lease2, manifest2
        h.case.fx.lease, h.case.fx.p = lease2, permit
        path2 = h.case.fx.root/'batch_0002_manifest.json'
        controller2 = controller_fixture.b.BatchController(
            h.case.g, manifest2, path2, selection_loader=h.case.selection,
            lifecycle_factory=h.case.life, worker_runner=h.run_worker,
            save=lambda value:controller_fixture.b.save_manifest(
                path2,value,free_provider=lambda:h.case.fx.free[0]))
        h.case.controller = controller2
        controller2.execute(manifest2['plan_sha256'])
        boundary_journal = h.journals[-1]
        assert boundary_journal.context['batch_id'] == 'fixture-batch-0002'
        assert boundary_journal.context['lease_id'] == lease2
        assert manifest2['phase'] == 'COMPLETE'
        assert h.case.g.snapshot()['leases'][lease2]['permit']['dates'] == [second_date]
    finally:
        h.teardown()
