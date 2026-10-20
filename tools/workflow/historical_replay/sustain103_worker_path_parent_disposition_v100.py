"""Restore only sustain103's exact failed parent after the missing --batch failure.

No batch, lease, attempt, permit, checkpoint or accepted output is changed.
The receipt is evidence of this disposition, never a replacement plan.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
sys.dont_write_bytecode = True
from tools.workflow.historical_replay import renew_sustained_active_lease_permit_v100 as r
from tools.workflow.historical_replay import sustain103_failed_attempt_disposition_v100 as prior

require = r.require
FORMAT = 'SUSTAIN103_WORKER_BATCH_PATH_PARENT_DISPOSITION_V100'
EVENT = 'RENEWED_WORKER_BATCH_PATH_PARENT_DISPOSITIONED'
FAILED_PARENT_SHA = '008373cab5c7c349556d5be0e412d2bd68e333445a7a83a3c3e3a756f44c8574'
BATCH_SHA = 'c8f7a0113176e1f34b895d0732eefed63f09023745390de4cecd3c3af46e7f82'
LEASE_SHA = 'cd984000c1a0abb1022a0c48f56c352c33d2cbeddb573e170c94dbb5bfcdc2ed'
LEDGER_SHA = '3d3ef6a7269aa00c47e237281145ba0388175e83fdacdea0ddc3b95d51c25a78'
PREVIOUS_SHA = 'd48e086a5edf4b9861e722e5e42a2d0c3078b106defa7d1c96ee65d5463ae578'
STOP_SHA = 'cecae9c4b44f0dcff41c4a4b948bcf7be6f8a729046eb03b91c297f7238630ee'
RENEWAL_SHA = '58a34daebd8dbe49dd8ece6c4ec46720ea37d8065d889a01acf76e1894e1d595'
SOURCE_COUNT = 73
CONTROL_BUDGET = 2 * 1024 * 1024
MAX_PENDING = 8


def receipt_path():
    return r.STATE_ROOT / 'failed_continuation_dispositions' / (
        'sustain103_parent_batch_path_' + FAILED_PARENT_SHA[:12] + '.json')


def envelope(body):
    return {'parent_disposition': body, 'sha256': r.digest(body)}


def verify_receipt(value):
    require(isinstance(value, dict) and set(value) == {'parent_disposition', 'sha256'},
            'PARENT_DISPOSITION_ENVELOPE_INVALID')
    body = value['parent_disposition']
    require(value['sha256'] == r.digest(body), 'PARENT_DISPOSITION_CORRUPT')
    require(body.get('format') == FORMAT and body.get('lease_id') == r.LEASE_ID and
            body.get('plan_sha256') == r.PARENT_PLAN_SHA and body.get('date') == prior.DATE and
            body.get('attempt_id') == prior.ATTEMPT_ID, 'PARENT_DISPOSITION_IDENTITY_CHANGED')
    require(r.digest(body.get('original_parent')) == FAILED_PARENT_SHA and
            r.digest(body.get('original_batch')) == BATCH_SHA and
            r.digest(body.get('original_lease')) == LEASE_SHA and
            r.digest(body.get('original_ledger')) == LEDGER_SHA,
            'PARENT_DISPOSITION_ORIGINAL_BINDINGS_CHANGED')
    require(body.get('adapter_sha256') == r.file_sha(Path(__file__)) and
            body.get('renewal_adapter_sha256') == r.file_sha(Path(r.__file__)),
            'PARENT_DISPOSITION_ADAPTER_CHANGED')
    require(isinstance(body.get('authorized_by'), str) and body['authorized_by'].strip() and
            all(body.get(key) is False for key in
                ('attempt_limit_changed', 'batch_changed', 'lease_changed', 'production_authorized')),
            'PARENT_DISPOSITION_AUTHORITY_CHANGED')
    return body


def target_parent(original, receipt_sha):
    value = json.loads(r.canonical(original))
    value['phase'] = 'RUNNING'
    value['blockers'] = []
    value.setdefault('recovery_history', []).append({
        'event': EVENT, 'receipt_sha256': receipt_sha,
        'date': prior.DATE, 'attempt_id': prior.ATTEMPT_ID,
    })
    return value


def read_envelope(path):
    value = r.read_json(path)
    require(value.get('sha256') == r.digest(value.get('manifest')),
            'MANIFEST_ENVELOPE_CORRUPT')
    return value['manifest']


def read_context(state):
    return {
        'parent': read_envelope(r.PARENT_MANIFEST),
        'batch': read_envelope(r.BATCH_MANIFEST),
        'lease': state['leases'].get(r.LEASE_ID),
        'ledger': r.read_json(r.LEDGER),
        'previous': r.read_json(prior._receipt_path()),
        'stop': r.read_json(prior.STOP_PATH),
        'renewal': r.read_json(r.RENEWAL_DIR / ('sustain103_' + r.LEASE_ID + '.json')),
    }


def validate_context(context, *, original_parent, receipt_sha, process_identity):
    """Read-only proof, repeated on every retry, including after parent promotion."""
    p, b, lease, ledger = (context[k] for k in ('parent', 'batch', 'lease', 'ledger'))
    require(r.digest(original_parent) == FAILED_PARENT_SHA and
            original_parent.get('phase') == 'FAILED_BLOCKED', 'FAILED_PARENT_BINDING_CHANGED')
    blockers = original_parent.get('blockers', [])
    require(len(blockers) == 1 and blockers[0].get('classification') == 'RenewalBlocked' and
            blockers[0].get('detail', '').startswith('RENEWED_WORKER_FAILED:1:') and
            'TypeError:argument should be a str or an os.PathLike' in blockers[0]['detail'] and
            'NoneType' in blockers[0]['detail'], 'PARENT_FAILURE_OUT_OF_SCOPE')
    target = target_parent(original_parent, receipt_sha)
    require(p in (original_parent, target), 'PARENT_CHANGED_DURING_DISPOSITION')
    require(p.get('plan_sha256') == r.PARENT_PLAN_SHA == r.digest(p.get('plan')) and
            Path(p.get('active_batch', '')).resolve() == r.BATCH_MANIFEST.resolve(),
            'PARENT_PLAN_OR_BATCH_CHANGED')
    require(r.digest(b) == BATCH_SHA and b.get('phase') == 'RUNNING' and
            b.get('lease') == r.LEASE_ID and b.get('active_date') == prior.DATE and
            b.get('plan_sha256') == r.digest(b.get('plan')), 'BATCH_BINDING_CHANGED')
    require(isinstance(lease, dict) and r.digest(lease) == LEASE_SHA,
            'LEASE_BINDING_CHANGED')
    require(lease.get('status') == 'RUNNING' and lease.get('active_date') == prior.DATE and
            lease.get('run_id') == 'capacity_capped_v100_sustain103_0054', 'LEASE_STATE_CHANGED')
    date = lease.get('dates', {}).get(prior.DATE, {})
    require(date.get('state') == 'RUNNING' and date.get('attempts') == 1 and
            date.get('attempt_id') == prior.ATTEMPT_ID, 'ATTEMPT_BINDING_CHANGED')
    prior.require_stale_owner(lease, process_identity=process_identity)
    old = prior.verify_envelope(context['previous'], expected_sha=PREVIOUS_SHA)
    require(prior.verify_active_disposition(lease) == old, 'PREVIOUS_DISPOSITION_CHANGED')
    require(r.file_sha(prior.STOP_PATH) == STOP_SHA == old.get('stop_record_sha256'),
            'ORIGINAL_STOP_CHANGED')
    require(p['plan']['source_pins'] == old['original_parent']['plan']['source_pins'] and
            b['plan']['source_pins'] == old['original_batch']['plan']['source_pins'],
            'SOURCE_PIN_MAP_CHANGED')
    for plan in (p['plan'], b['plan']):
        _, pins = r._verify_source_bindings(plan)
        require(len(pins) == SOURCE_COUNT, 'SOURCE_BINDING_COUNT_CHANGED')
    require(r.digest(ledger) == LEDGER_SHA and ledger.get('generation') == 2 and
            ledger.get('dates', {}).get(prior.DATE) is None, 'ACCEPTED_CHECKPOINT_CHANGED')
    require(not lease.get('workers') and
            not any(a.get('date') == prior.DATE for a in lease.get('artifacts', {}).values()) and
            not any(a.get('date') == prior.DATE for a in lease.get('directory_claims', {}).values()) and
            lease.get('publication') is None and
            lease.get('accounting', {}).get(prior.DATE) is None and
            lease.get('accepted_dates', {}).get(prior.DATE) is None and
            b.get('completed', {}).get(prior.DATE) is None and
            p.get('completed', {}).get(prior.DATE) is None, 'MAY31_OUTPUT_OR_WORKER_PRESENT')
    owned = Path(lease['owned_root'])
    require(not (owned / '.work' / prior.DATE).exists() and
            not (owned / 'accepted' / prior.DATE).exists(), 'MAY31_SCRATCH_OR_OUTPUT_PRESENT')
    accepted = ledger['dates'].get(r.ACTIVE_DATE, {})
    require(accepted.get('state') == 'COMPLETE_ACCEPTED' and
            accepted.get('receipt_sha256') == r.EXPECTED_RECEIPT and
            b.get('completed', {}).get(r.ACTIVE_DATE, {}).get('receipt_sha256') == r.EXPECTED_RECEIPT and
            lease.get('accounting', {}).get(r.ACTIVE_DATE, {}).get('receipt_sha256') == r.EXPECTED_RECEIPT and
            lease['accounting'][r.ACTIVE_DATE].get('checkpoint_generation') == 2,
            'MAY30_ACCEPTED_EVIDENCE_CHANGED')
    bundle = Path(accepted['bundle'])
    require(bundle.is_relative_to(owned / 'accepted' / r.ACTIVE_DATE) and
            r.file_sha(bundle / 'acceptance_receipt.json') == r.EXPECTED_RECEIPT,
            'MAY30_PHYSICAL_RECEIPT_CHANGED')
    permit = lease['permit']
    require(permit == b['plan']['permit'] and r.digest(permit) == lease['permit_sha256'] ==
            b['plan']['permit_sha256'] and permit.get('max_attempts') == 1 and
            permit.get('retry_dates') == [], 'ORIGINAL_PERMIT_OR_RETRY_POLICY_CHANGED')
    renewal = r.verify_envelope(context['renewal'], RENEWAL_SHA)
    require(renewal.get('authorization') == 'EXPLICIT_OPERATOR_RENEWAL' and
            prior.DATE in renewal.get('authorized_dates', []), 'RENEWAL_SCOPE_CHANGED')
    r.verify_live_binding(renewal, parent=target, batch=b, lease=lease, ledger=ledger,
                          now_epoch=int(time.time()), expected_sha=RENEWAL_SHA)
    r.validated_batch_path(r.BATCH_MANIFEST)
    return target


def publish_receipt(path, body, *, inject=lambda _: None):
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = envelope(body)
    raw = (r.canonical(expected) + '\n').encode('utf-8')
    require(len(raw) <= CONTROL_BUDGET, 'DISPOSITION_CONTROL_CAP_EXCEEDED')
    require(len(list(path.parent.glob(path.name + '.pending.*'))) < MAX_PENDING,
            'PENDING_DISPOSITION_LIMIT_REQUIRES_REVIEW')
    pending = path.with_name(path.name + '.pending.' + uuid.uuid4().hex)
    with pending.open('xb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    inject('after_durable_receipt_temp')
    try:
        os.link(pending, path)
    except FileExistsError:
        require(r.read_json(path) == expected, 'CONFLICTING_PARENT_DISPOSITION')
    inject('after_receipt')
    return expected['sha256']


def promote_parent(target, governance, *, inject=lambda _: None):
    from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch_api
    path = r.PARENT_MANIFEST
    require(len(list(path.parent.glob(path.name + '.parent_disposition.*'))) < MAX_PENDING,
            'PENDING_PARENT_LIMIT_REQUIRES_REVIEW')
    stage = path.with_name(path.name + '.parent_disposition.' + uuid.uuid4().hex)
    batch_api.save_manifest(stage, target, free_provider=governance._free)
    require(read_envelope(stage) == target, 'PARENT_STAGE_CORRUPT')
    inject('after_parent_stage')
    batch_api.durable_replace(stage, path)
    inject('after_parent_replace')


def execute_locked(governance, authorized_by, *, process_identity, inject=lambda _: None):
    """Caller holds the continuation lock; volume transaction protects the proof."""
    require(isinstance(authorized_by, str) and bool(authorized_by.strip()), 'OPERATOR_ID_REQUIRED')
    with governance.transaction() as state:
        context = read_context(state)
        path = receipt_path()
        require(governance._free() >= governance._required(state) + CONTROL_BUDGET,
                'CURRENT_CAPACITY_DENIED')
        if path.exists():
            value = r.read_json(path)
            body = verify_receipt(value)
            require(body.get('authorized_by') == authorized_by, 'DISPOSITION_AUTHORIZER_CONFLICT')
            require(all(r.file_sha(Path(p)) == sha for p, sha in body['protected_files'].items()),
                    'PROTECTED_DISPOSITION_EVIDENCE_CHANGED')
            require(context['batch'] == body['original_batch'] and
                    context['lease'] == body['original_lease'] and
                    context['ledger'] == body['original_ledger'] and
                    context['previous'] == body['previous_disposition'] and
                    context['stop'] == body['original_stop'], 'DISPOSITION_CONTEXT_CHANGED')
            sha = value['sha256']
            original = body['original_parent']
        else:
            original = context['parent']
            validate_context(context, original_parent=original, receipt_sha='0' * 64,
                             process_identity=process_identity)
            protected = [r.BATCH_MANIFEST, r.LEDGER, prior._receipt_path(), prior.STOP_PATH,
                         r.RENEWAL_DIR / ('sustain103_' + r.LEASE_ID + '.json'),
                         Path(context['ledger']['dates'][r.ACTIVE_DATE]['bundle']) / 'acceptance_receipt.json']
            body = {
                'format': FORMAT, 'lease_id': r.LEASE_ID, 'plan_sha256': r.PARENT_PLAN_SHA,
                'date': prior.DATE, 'attempt_id': prior.ATTEMPT_ID,
                'authorized_by': authorized_by, 'authorized_utc_epoch': int(time.time()),
                'adapter_sha256': r.file_sha(Path(__file__)),
                'renewal_adapter_sha256': r.file_sha(Path(r.__file__)),
                'original_parent': original, 'original_batch': context['batch'],
                'original_lease': context['lease'], 'original_ledger': context['ledger'],
                'previous_disposition': context['previous'], 'original_stop': context['stop'],
                'renewal_sha256': RENEWAL_SHA,
                'protected_files': {str(p): r.file_sha(p) for p in protected},
                'terminal_evidence': {p.name: p.read_text(encoding='utf-8') for p in
                    (ROOT / 'artifacts/current_run/terminal_output').glob('*.txt')},
                'attempt_limit_changed': False, 'batch_changed': False, 'lease_changed': False,
                'production_authorized': False,
            }
            sha = publish_receipt(path, body, inject=inject)
            verify_receipt(r.read_json(path))
        # Revalidate after the immutable journal is durable and before any write.
        target = validate_context(context, original_parent=original, receipt_sha=sha,
                                  process_identity=process_identity)
        inject('before_parent')
        require(read_envelope(r.PARENT_MANIFEST) == context['parent'], 'PARENT_CHANGED_BEFORE_PROMOTION')
        if context['parent'] != target:
            promote_parent(target, governance, inject=inject)
        return {'is_ready': True, 'decision': 'SUSTAIN103_WORKER_PATH_PARENT_DISPOSITIONED',
                'blocker_count': 0, 'receipt_path': str(path), 'receipt_sha256': sha,
                'parent_phase': 'RUNNING', 'batch_changed': False, 'lease_changed': False,
                'attempt_limit_changed': False, 'production_executed': False}


def apply_live(*, authorized, authorized_by, plan_sha256, lease_id, attempt_id, failed_parent_sha):
    operator = prior.validate_authorization(authorized=authorized, authorized_by=authorized_by,
        plan_sha256=plan_sha256, lease_id=lease_id, attempt_id=attempt_id)
    require(failed_parent_sha == FAILED_PARENT_SHA, 'FAILED_PARENT_ARGUMENT_MISMATCH')
    from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
    from signalforge.runtime.storage_governance_v100 import process_identity
    with v103.continuation.single_operator(r.PARENT_MANIFEST):
        return execute_locked(v103.batch.state_governance(), operator, process_identity=process_identity)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--authorize-parent-disposition', action='store_true')
    parser.add_argument('--authorized-by')
    parser.add_argument('--parent-plan-sha256')
    parser.add_argument('--lease')
    parser.add_argument('--attempt-id')
    parser.add_argument('--failed-parent-sha256')
    args = parser.parse_args(argv)
    try:
        result = apply_live(authorized=args.apply and args.authorize_parent_disposition,
            authorized_by=args.authorized_by, plan_sha256=args.parent_plan_sha256,
            lease_id=args.lease, attempt_id=args.attempt_id, failed_parent_sha=args.failed_parent_sha256)
    except Exception as error:
        result = {'is_ready': False, 'decision': 'SUSTAIN103_PARENT_DISPOSITION_BLOCKED',
                  'blocker_count': 1, 'blockers': [type(error).__name__ + ':' + str(error)],
                  'production_executed': False}
    r.write_terminal(result)
    print(json.dumps(result, indent=2, sort_keys=True), flush=True)
    return 0 if result['is_ready'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
