"""Exact sustain103_0038 failed-state disposition and publication only.

No worker, retry, cleanup, finish_date, permit renewal, or production advance.
The immutable authorization evidence is the write-ahead record for the three
independently durable control records. The parent is activated LAST.
"""
from __future__ import annotations

import argparse
import ast
import copy
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys
import time
import textwrap
import types
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT/'src')]
sys.dont_write_bytecode = True

from tools.workflow.historical_replay import continuous_production_recovery_v103 as runner
from tools.workflow.historical_replay import reconcile_nov01_prepublication_boundary_v100 as publication
from signalforge.runtime.storage_governance_v100 import (
    NativeFile, canonical, digest, internal_io, process_identity, require,
    safe_path, sha, _kernel,
)

b = runner.batch
OUT = ROOT/'artifacts/current_run/551_recover_nov28_failed_continuation_v100'
PARENT = b.OUT/'continuations/sustain103/run_manifest.json'
CHILD = b.OUT/'batches/sustain103_0038/batch_manifest.json'
FORMAT = 'NOV28_FAILED_CONTINUATION_DISPOSITION_V100'
MARKER = 'nov28_failed_continuation_disposition_v100'
PUBLICATION_ADAPTER_SHA = '6231c222577f9622b24d233c9d5cbf4ebbfabec4de06765f061891e7511e24fa'
SPEC = {
    'date': '2022-11-28', 'lease': '4a658b8ffde449dc92ce989fac13661a',
    'attempt': '88d28f7a8c314a9c9e13fdd151850164',
    'parent_plan': 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c',
    'child_plan': 'a908f75968806aa5440e336555a3f18910e08bdabd90567bdb3720dfc433d8f0',
    'parent_file': '5a97217d14ca59694beece48ca5f3b3d1a0bd4c64a5a226010f7f613c82ea049',
    'child_file': '7c34614ab846c2bfeec5752f5f6fee8aa696952ab3c8b86813892748d0c006b0',
    'failed_lease': '5d65f769d7e9c74784e41a04dfc3e6b1ab28a5a6bea3198f9dabb5ab93564a7b',
    'worker': 'c4c076402b24f20ce1e194106188c5f265a52ec5ee7b474b41cbeab6fb7f6ef7',
    'receipt': '92c991fe01ecae15fe39de9989b6f2c8c141c96787b52cf7c42418e9f7c63d8a',
    'checkpoint': '72cdc8b861cb5e9e20424de347f4d4632ac00d57af4ed0f6d1bb0fcbc177c165',
    'stop_name': 'stop_4a658b8f_dba6d177.json',
    'stop_sha256': '2165291267044e7e159468d054d261f5178c51fa5e54fbccde0a70b419c674f0',
    'prefix': ['2022-11-17', '2022-11-18', '2022-11-21', '2022-11-22', '2022-11-23', '2022-11-25'],
    'generation': 6, 'file_count': 55,
}


@dataclass
class Context:
    g: object
    life: object
    parent: Path
    child: Path
    out: Path
    spec: dict
    qualified_payloads: dict


def read_evidence(path):
    envelope = b.read(path)
    require(envelope['sha256'] == digest(envelope['evidence']), 'DISPOSITION_EVIDENCE_HASH_CONFLICT')
    return envelope['evidence']


def immutable(g, path, value, *, inject=lambda phase: None):
    """No overwrite. Torn unique pending files remain evidence; retries use a new one."""
    path = Path(path).absolute()
    payload = canonical({'evidence': value, 'sha256': digest(value)}) + b'\n'
    require(len(payload) <= 8*1024**2, 'DISPOSITION_EVIDENCE_CAP')
    with g.transaction() as state:
        lease_id = value['spec']['lease'] if 'spec' in value else value.get('lease')
        require(lease_id and state['leases'][lease_id]['permit']['expires_epoch'] > time.time(),
                'ORIGINAL_PERMIT_EXPIRED')
        safe_path(path, path.parent)
        if path.exists():
            require(path.read_bytes() == payload, 'IMMUTABLE_DISPOSITION_CONFLICT')
            return sha(path)
        require(len(list(path.parent.glob(path.name+'.pending_*'))) < 8, 'DISPOSITION_PENDING_EVIDENCE_CAP')
        unit = g.allocation_unit
        rounded = ((len(payload)+unit-1)//unit)*unit
        g._capacity(state, extra=2*rounded+4*unit)
        with internal_io():
            path.parent.mkdir(parents=True, exist_ok=True)
            pending = path.with_name(path.name+'.pending_'+uuid.uuid4().hex)
            with pending.open('xb') as stream:
                stream.write(payload); stream.flush(); os.fsync(stream.fileno())
            inject('after_evidence_pending')
            require(_kernel().MoveFileExW(str(pending), str(path), 8), 'IMMUTABLE_DISPOSITION_PROMOTION_FAILED')
        require(path.read_bytes() == payload, 'DISPOSITION_DURABILITY_CONFLICT')
        return sha(path)


def targets(evidence, record):
    parent, child = copy.deepcopy(evidence['parent']), copy.deepcopy(evidence['child'])
    for manifest in (parent, child):
        manifest['phase'] = 'RUNNING'
        manifest['blockers'] = []
        manifest.pop('failure', None)
        manifest[MARKER] = record
    return parent, child


def binding(ctx):
    s = ctx.spec
    require(sha(Path(publication.__file__)) == PUBLICATION_ADAPTER_SHA, 'PUBLICATION_ADAPTER_CHANGED')
    require(ctx.life.fixture == ctx.g.fixture_mode, 'FIXTURE_MODE_MISMATCH')
    if not ctx.g.fixture_mode:
        require(s == SPEC and ctx.parent == PARENT and ctx.child == CHILD and ctx.out == OUT,
                'EXACT_NOV28_SCOPE_REQUIRED')
        require(ctx.life.root == ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0038',
                'EXACT_NOV28_OWNERSHIP_REQUIRED')
    parent, child = b.load_manifest(ctx.parent), b.load_manifest(ctx.child)
    require(parent['plan_sha256'] == s['parent_plan'] and child['plan_sha256'] == s['child_plan'],
            'ORIGINAL_PLAN_HASH_CONFLICT')
    require(Path(parent['active_batch']) == ctx.child and child['lease'] == s['lease'] and
            child['active_date'] == s['date'], 'CONTINUATION_CHILD_IDENTITY_CONFLICT')
    for manifest in (parent, child):
        for name, value in manifest['plan']['source_pins'].items():
            require(sha(ROOT/name) == value, 'BOUND_SOURCE_CHANGED:'+name)
    l = ctx.g.snapshot()['leases'][s['lease']]
    require(l['permit'] == child['plan']['permit'] and l['permit_sha256'] == child['plan']['permit_sha256'] ==
            digest(l['permit']) and l['owned_root'] == str(ctx.life.root) and
            l['dates'][s['date']]['attempt_id'] == s['attempt'], 'ORIGINAL_LEASE_BINDING_CONFLICT')
    require(l['permit']['expires_epoch'] > time.time(), 'ORIGINAL_PERMIT_EXPIRED')
    require(s['date'] in l['permit']['dates'] and sorted(child['completed']) == s['prefix'],
            'ACCEPTED_PREFIX_SCOPE_CONFLICT')
    require(publication.dead_or_current(l['owner'], current_allowed=MARKER in l) and
            all(process_identity(w['pid']) is None for w in l['workers']), 'SURVIVING_OWNER_OR_WORKER')
    require(all(key == s['lease'] or other['status'] in ('CLOSED', 'FAILED_BLOCKED')
                for key, other in ctx.g.snapshot()['leases'].items()), 'OTHER_ACTIVE_LEASE')
    require(sha(ctx.g.root/s['stop_name']) == s['stop_sha256'], 'ORIGINAL_STOP_EVIDENCE_CHANGED')
    return parent, child, l


def verify_prefix(ctx, baseline, l):
    cp = b.read(ctx.life.ledger); s = ctx.spec
    require({d: cp['dates'].get(d) for d in s['prefix']} == baseline['checkpoint']['dates'],
            'ACCEPTED_CHECKPOINT_CHANGED')
    require(set(cp['dates']) in (set(s['prefix']), set(s['prefix']) | {s['date']}) and
            cp['generation'] == s['generation'] + (s['date'] in cp['dates']), 'CHECKPOINT_GENERATION_CONFLICT')
    for date in s['prefix']:
        e = cp['dates'][date]
        require(l['dates'][date] == baseline['lease']['dates'][date] and
                l['accounting'][date] == baseline['lease']['accounting'][date] and
                l['dates'][date]['state'] == e['state'] == 'COMPLETE_ACCEPTED' and
                e['receipt_sha256'] == l['accounting'][date]['receipt_sha256'] ==
                sha(Path(e['bundle'])/'acceptance_receipt.json'), 'ACCEPTED_PREFIX_CHANGED')


class RunningView:
    """Read-only lease projection: lets the existing verifier inspect failed staging."""
    def __init__(self, ctx):
        self.ctx = ctx
        self.policy, self._free, self._required = ctx.g.policy, ctx.g._free, ctx.g._required

    def snapshot(self):
        state = self.ctx.g.snapshot(); s = self.ctx.spec
        lease = copy.deepcopy(state['leases'][s['lease']])
        lease['status'], lease['active_date'] = 'RUNNING', s['date']
        lease['dates'][s['date']]['state'] = 'RUNNING'
        state['leases'][s['lease']] = lease
        return state


def publication_plan(ctx, baseline):
    s, original = ctx.spec, baseline['lease']
    work = ctx.life.root/'.work'/s['date']/s['attempt']
    return {'date': s['date'], 'attempt_id': s['attempt'], 'permit_sha256': original['permit_sha256'],
            'staging': str(work.parent/('publish_'+s['attempt'])),
            'accepted': str(ctx.life.root/'accepted'/s['date']/s['attempt']),
            'worker': str(work/'worker_result_production_v100.json'), 'worker_sha256': s['worker'],
            'receipt_sha256': s['receipt'], 'checkpoint': baseline['checkpoint'],
            'accepted_accounting': {d: original['accounting'][d] for d in s['prefix']},
            'artifacts': {aid: {'path': a['path'], 'identity': {k: a[k] for k in publication.FIELDS}}
                          for aid, a in original['artifacts'].items() if a['date'] == s['date']}}


def commit_manifest(ctx, path, original, target, *, inject=lambda phase: None, label='control'):
    """Existing envelope writer, serialized with the native volume transaction."""
    with ctx.g.transaction() as state:
        l = state['leases'][ctx.spec['lease']]
        require(l['permit']['expires_epoch'] > time.time(), 'ORIGINAL_PERMIT_EXPIRED')
        require(l['owner'] == process_identity() and MARKER in l, 'DISPOSITION_OWNER_REQUIRED')
        current = b.load_manifest(path)
        require(current in (original, target), 'CONTROL_RECORD_CHANGED_BEFORE_COMMIT')
        if current == target:
            return
        require(len(list(path.parent.glob(path.name+'.nov28_*.pending*'))) < 8, 'CONTROL_PENDING_EVIDENCE_CAP')
        size = len(canonical(target))+4096
        ctx.g._capacity(state, extra=2*size+4*ctx.g.allocation_unit)
        # The accepted envelope writer targets a unique staging name, so a torn
        # PID-named temp never requires overwriting/deleting previous evidence.
        staging = path.with_name(path.name+'.nov28_'+uuid.uuid4().hex[:12]+'.pending')
        b.save_manifest(staging, target)
        with NativeFile(staging, path.parent, pin=True) as native:
            require(native.info['link_count'] == 1 and native.info['logical_bytes'] <= 1024**2 and
                    b.load_manifest(staging) == target, 'CONTROL_STAGING_ENVELOPE_CONFLICT')
        inject('after_'+label+'_staging')
        with internal_io():
            b.durable_replace(staging, path)


def reconcile_checkpoint_intent(ctx, baseline):
    """Complete the existing metadata protocol if rename preceded registry commit.

    commit_checkpoint returns early for an already accepted physical checkpoint;
    in that case its outstanding native metadata intent still needs completion.
    Never synthesize a checkpoint or perform another accepted-date calculation.
    """
    l = ctx.g.snapshot()['leases'][ctx.spec['lease']]
    pending = l.get('metadata_publications', {}).get(str(ctx.life.ledger))
    if not pending or pending['state'] != 'INTENT':
        return
    require(l['publication'] and l['publication']['state'] == 'PUBLISHED', 'CHECKPOINT_PUBLICATION_REQUIRED')
    source = Path(pending['source'])
    candidate_path = source if source.exists() else ctx.life.ledger
    safe_path(candidate_path, ctx.life.root)
    ctx.life._metadata_target_proof(pending, candidate_path)
    candidate = b.read(candidate_path); s = ctx.spec
    require(candidate['generation'] == s['generation']+1 and
            set(candidate['dates']) == set(s['prefix']) | {s['date']} and
            {d: candidate['dates'][d] for d in s['prefix']} == baseline['checkpoint']['dates'],
            'PENDING_CHECKPOINT_PREFIX_CONFLICT')
    entry = candidate['dates'][s['date']]
    require(entry['state'] == 'COMPLETE_ACCEPTED' and entry['bundle'] == l['publication']['accepted'] and
            entry['receipt_sha256'] == s['receipt'] and entry['manifest_sha256'] == l['permit']['manifest_sha256'],
            'PENDING_CHECKPOINT_IDENTITY_CONFLICT')
    ctx.life.atomic_json(ctx.life.ledger, candidate)


@contextmanager
def durable_checkpoint_scope(life):
    """Keep accepted metadata intent transactions durable before physical replace.

    The old publication method wraps commit_checkpoint in an outer transaction;
    nested atomic_json intent transactions then cannot become durable before
    rename. Remove ONLY that wrapper for this isolated, operator-locked recovery.
    The existing atomic_json writer supplies its own native volume transactions.
    All publication, receipt, checkpoint and accounting bodies remain accepted.
    """
    original = life.resume_publication
    function = original.__func__
    require(sha(Path(function.__code__.co_filename)) ==
            '18a0b3b8c6b89fed0b0af7043f700abd7e84a4ed85cd37441cb646f18f18ba70',
            'PUBLICATION_CHECKPOINT_OWNER_CHANGED')
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    expected = ast.parse('with self.g.transaction():\n    checkpoint = self.store.commit_checkpoint(self.ledger, accepted, self.manifest, date)').body[0]
    class SeparateIntent(ast.NodeTransformer):
        count = 0
        def visit_With(self, node):
            if ast.dump(node) == ast.dump(expected):
                self.count += 1
                return node.body
            return self.generic_visit(node)
    change = SeparateIntent(); tree = change.visit(tree)
    require(change.count == 1, 'EXACT_CHECKPOINT_TRANSACTION_WRAPPER_REQUIRED')
    namespace = dict(function.__globals__)
    exec(compile(ast.fix_missing_locations(tree), str(Path(__file__)), 'exec'), namespace)
    life.resume_publication = types.MethodType(namespace[function.__name__], life)
    try:
        yield
    finally:
        life.resume_publication = original


def verify(ctx, baseline, *, evidence_sha=None):
    parent, child, l = binding(ctx); s = ctx.spec
    require(baseline['format'] == FORMAT and baseline['spec'] == s and
            baseline['adapter_sha256'] == sha(Path(__file__)) and
            digest(baseline['lease']) == s['failed_lease'], 'DISPOSITION_BASELINE_CONFLICT')
    for name in ('parent', 'child', 'checkpoint'):
        raw = baseline[name+'_raw']
        expected = s[name+'_file'] if name != 'checkpoint' else s['checkpoint']
        require(hashlib.sha256(raw.encode('utf-8')).hexdigest() == expected,
                'FAILED_EVIDENCE_BYTES_CHANGED:'+name)
        original = json.loads(raw)
        require((original['manifest'] if name != 'checkpoint' else original) == baseline[name],
                'FAILED_EVIDENCE_CONTENT_CHANGED:'+name)
    require(hashlib.sha256(baseline['stop_raw'].encode('utf-8')).hexdigest() == s['stop_sha256'],
            'FAILED_STOP_EVIDENCE_CHANGED')
    record = {'evidence_sha256': evidence_sha, 'adapter_sha256': baseline['adapter_sha256'],
              'original_lease_sha256': s['failed_lease']}
    pt, ct = targets(baseline, record)
    require(parent == baseline['parent'] or evidence_sha and parent == pt, 'PARENT_DISPOSITION_CONFLICT')
    require(child == baseline['child'] or evidence_sha and child == ct, 'CHILD_DISPOSITION_CONFLICT')
    if MARKER in l:
        require(l[MARKER] == record and l['status'] == 'RUNNING' and l['active_date'] == s['date'] and
                l['dates'][s['date']]['state'] == 'RUNNING', 'LEASE_DISPOSITION_CONFLICT')
        for key in ('permit', 'permit_sha256', 'run_id', 'owned_root', 'peak_cap', 'stop_remaining', 'workers', 'error'):
            require(l.get(key) == baseline['lease'].get(key), 'LEASE_INVARIANT_CHANGED:'+key)
        require({d: v for d, v in l['dates'].items() if d != s['date']} ==
                {d: v for d, v in baseline['lease']['dates'].items() if d != s['date']}, 'OTHER_DATE_CHANGED')
        require({k: v for k, v in l['dates'][s['date']].items() if k != 'state'} ==
                {k: v for k, v in baseline['lease']['dates'][s['date']].items() if k != 'state'}, 'ATTEMPT_CHANGED')
    else:
        require(digest(l) == s['failed_lease'] and parent == baseline['parent'] and child == baseline['child'],
                'FAILED_STATE_CHANGED')
    verify_prefix(ctx, baseline, l)
    plan = publication_plan(ctx, baseline)
    w = b.read(plan['worker']); result = w['result']
    require(sha(Path(plan['worker'])) == s['worker'] and w['decision_date'] == s['date'] and
            w['manifest_sha256'] == l['permit']['manifest_sha256'] and
            w['execution_mode'] == l['permit']['execution_mode'] and w['second_replay_executed'] is False and
            w['qualified_determinism_revalidated'] is True and w['payload_hashes'] == ctx.qualified_payloads and
            result['decision_date'] == s['date'] and result['classification'] == 'EXACT_HISTORICAL_PARITY' and
            all(result[k] is True for k in ('stage12_exact_parity', 'stage13_exact_parity',
                'candidate_identity_parity', 'historical_ordering_parity', 'stage12_semantic_parity',
                'stage13_semantic_parity')), 'SEALED_WORKER_PARITY_CONFLICT')
    require(len(plan['artifacts']) == s['file_count'], 'ORIGINAL_SEALED_FILE_POPULATION_CHANGED')
    evidence = publication.verify_orphan(RunningView(ctx), s['lease'], ctx.life, plan,
                                         current_allowed=MARKER in l)
    return record, plan, evidence


def recover(ctx, *, plan_sha256, authorize_disposition=False, authorize_publication=False,
            inject=lambda phase: None):
    require(authorize_disposition and authorize_publication, 'EXPLICIT_DISPOSITION_AND_PUBLICATION_AUTHORIZATION_REQUIRED')
    require(plan_sha256 == ctx.spec['parent_plan'], 'EXPLICIT_ORIGINAL_PLAN_HASH_REQUIRED')
    parent, child, lease = binding(ctx); s = ctx.spec
    path = ctx.out/'failed_state_evidence.json'
    if path.exists():
        baseline = read_evidence(path)
    else:
        require(sha(ctx.parent) == s['parent_file'] and sha(ctx.child) == s['child_file'] and
                digest(lease) == s['failed_lease'] and sha(ctx.life.ledger) == s['checkpoint'],
                'EXACT_FAILED_SNAPSHOT_REQUIRED')
        require(parent['phase'] == child['phase'] == lease['status'] == 'FAILED_BLOCKED' and
                child['failure']['detail'] == lease['error']['detail'] ==
                'PARTIAL_DATE_REQUIRES_EXPLICIT_RETRY_GATE' and lease['active_date'] is None and
                lease['publication'] is None, 'FAILED_CAUSE_CONFLICT')
        baseline = {'format': FORMAT, 'spec': s, 'adapter_sha256': sha(Path(__file__)),
                    'storage_class': 'REQUIRED_ACCEPTED_EVIDENCE', 'retention_owner': lease['run_id'],
                    'parent': parent, 'child': child, 'lease': copy.deepcopy(lease),
                    'parent_raw': ctx.parent.read_bytes().decode('utf-8'),
                    'child_raw': ctx.child.read_bytes().decode('utf-8'),
                    'checkpoint_raw': ctx.life.ledger.read_bytes().decode('utf-8'),
                    'checkpoint': b.read(ctx.life.ledger),
                    'stop_raw': (ctx.g.root/s['stop_name']).read_bytes().decode('utf-8')}
        shared = ROOT/'artifacts/current_run/terminal_output'
        baseline['prior_terminal'] = {name: (shared/name).read_text(encoding='utf-8')
                                     for name in ('compact_result.txt', 'errors.txt', 'run_console.txt')
                                     if (shared/name).exists()} if not ctx.g.fixture_mode else {}
        verify(ctx, baseline)
        if not ctx.life.fixture:
            ctx.life.verify_bound_authorities()
        immutable(ctx.g, path, baseline, inject=inject)
    evidence_sha = sha(path)
    record, plan, _ = verify(ctx, baseline, evidence_sha=evidence_sha)
    if not ctx.life.fixture:
        ctx.life.verify_bound_authorities()
    inject('after_evidence')
    # One accepted volume transaction adopts ownership and restores ONLY the
    # authorized original date/attempt. The immutable snapshot precedes it.
    with ctx.g.transaction() as state:
        l = state['leases'][s['lease']]
        require(l['permit']['expires_epoch'] > time.time(), 'ORIGINAL_PERMIT_EXPIRED')
        if MARKER not in l:
            require(digest(l) == s['failed_lease'], 'FAILED_LEASE_CHANGED_BEFORE_COMMIT')
            ctx.g.resume_reconcile(s['lease'], owner_identity=l['owner'],
                                   manifest_sha256=l['permit']['manifest_sha256'], policy_sha256=ctx.g.policy.sha256)
            l[MARKER] = record
            l['status'], l['active_date'] = 'RUNNING', s['date']
            l['dates'][s['date']]['state'] = 'RUNNING'
        else:
            require(l[MARKER] == record, 'DISPOSITION_RECEIPT_CONFLICT')
            ctx.g.resume_reconcile(s['lease'], owner_identity=l['owner'],
                                   manifest_sha256=l['permit']['manifest_sha256'], policy_sha256=ctx.g.policy.sha256)
        ctx.g._capacity(state)
    inject('after_lease')
    verify(ctx, baseline, evidence_sha=evidence_sha)
    parent_target, child_target = targets(baseline, record)
    commit_manifest(ctx, ctx.child, baseline['child'], child_target, inject=inject, label='child')
    inject('after_child')
    # Reuse the accepted publication-only protocol, including durable intent,
    # same-volume promotion, checkpoint recovery, accounting and full validation.
    _, _, current = verify(ctx, baseline, evidence_sha=evidence_sha)
    if not (current['phase'] == 'PROMOTED' and current['accounting_complete']):
        reconcile_checkpoint_intent(ctx, baseline)
        with durable_checkpoint_scope(ctx.life):
            publication.recover_publication(ctx.g, s['lease'], ctx.life, plan, authorized=True, inject=inject)
    inject('after_publication')
    _, _, proof = verify(ctx, baseline, evidence_sha=evidence_sha)
    require(proof['checkpoint_generation'] == s['generation']+1 and proof['accounting_complete'],
            'NOV28_PUBLICATION_ACCEPTANCE_INCOMPLETE')
    completed = {'format': FORMAT, 'evidence_sha256': evidence_sha, 'lease': s['lease'],
                 'date': s['date'], 'attempt_id': s['attempt'],
                 'parent_plan_sha256': s['parent_plan'], 'child_plan_sha256': s['child_plan'],
                 'receipt_sha256': s['receipt'], 'checkpoint_generation': s['generation']+1,
                 'verified_file_count': proof['verified_file_count'], 'accepted_prefix_count': len(s['prefix']),
                 'scratch_release_executed': False, 'production_continuation_executed': False}
    immutable(ctx.g, ctx.out/'publication_completion.json', completed)
    inject('before_parent')
    # Commit point for ordinary production resume: never clear the parent
    # failure before publication and immutable completion evidence are durable.
    commit_manifest(ctx, ctx.parent, baseline['parent'], parent_target, inject=inject, label='parent')
    inject('after_parent')
    verify(ctx, baseline, evidence_sha=evidence_sha)
    return {'is_ready': True, 'decision': 'NOV28_DISPOSITION_PUBLICATION_RECONCILED_SCRATCH_PRESERVED',
            'blocker_count': 0, **completed, 'next_gate': 'SEPARATELY_AUTHORIZE_ORIGINAL_V103_CONTINUATION'}


def execute(plan_sha256, *, authorize_disposition=False, authorize_publication=False):
    # Fail before opening governance or acquiring any lock without both grants.
    require(authorize_disposition and authorize_publication, 'EXPLICIT_DISPOSITION_AND_PUBLICATION_AUTHORIZATION_REQUIRED')
    require(plan_sha256 == SPEC['parent_plan'], 'EXPLICIT_ORIGINAL_PLAN_HASH_REQUIRED')
    runner.verify_predecessor()
    with runner.continuation.single_operator(PARENT):
        g = b.state_governance()
        child = b.load_manifest(CHILD)
        require(child['lease'] == SPEC['lease'], 'EXACT_NOV28_SCOPE_REQUIRED')
        life = b.BatchController(g, child, CHILD).life(SPEC['lease'], SPEC['date'])
        ctx = Context(g, life, PARENT, CHILD, OUT, SPEC, runner.qualification(SPEC['date']))
        return recover(ctx, plan_sha256=plan_sha256, authorize_disposition=True, authorize_publication=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', required=True)
    parser.add_argument('--plan-sha256', required=True)
    parser.add_argument('--authorize-nov28-disposition', action='store_true')
    parser.add_argument('--authorize-nov28-publication', action='store_true')
    args = parser.parse_args()
    try:
        result = execute(args.plan_sha256, authorize_disposition=args.authorize_nov28_disposition,
                         authorize_publication=args.authorize_nov28_publication)
    except Exception as error:
        result = {'is_ready': False, 'decision': 'NOV28_DISPOSITION_PUBLICATION_BLOCKED', 'blocker_count': 1,
                  'error': type(error).__name__+': '+str(error), 'production_continuation_executed': False}
    # Existing convention: exactly three shared terminal files, package JSON in OUT.
    # Preserve original terminal evidence even if an unauthorized invocation fails.
    require(b.shutil.disk_usage(ROOT).free >= 75*b.GIB+2*1024**2, 'NO_SAFE_TERMINAL_METADATA_CAPACITY')
    OUT.mkdir(parents=True, exist_ok=True)
    shared = ROOT/'artifacts/current_run/terminal_output'
    prior = OUT/'prior_terminal'; prior.mkdir(exist_ok=True)
    for name in ('compact_result.txt', 'errors.txt', 'run_console.txt'):
        if (shared/name).exists() and not (prior/name).exists():
            with (prior/name).open('xb') as stream:
                stream.write((shared/name).read_bytes()); stream.flush(); os.fsync(stream.fileno())
    (OUT/'latest_result.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    (shared/'compact_result.txt').write_text(''.join(k+': '+json.dumps(v)+'\n' for k,v in result.items()), encoding='utf-8')
    (shared/'errors.txt').write_text(result.get('error', '')+('\n' if result.get('error') else ''), encoding='utf-8')
    (shared/'run_console.txt').write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(result, indent=2), flush=True)
    return 0 if result['is_ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
