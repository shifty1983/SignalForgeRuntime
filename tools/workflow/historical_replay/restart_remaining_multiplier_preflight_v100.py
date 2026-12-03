"""Offline authority-only scan; durable per-date bookkeeping, no stage execution."""
from __future__ import annotations
import ast
import hashlib
import json
import math
import msvcrt
import os
from pathlib import Path
import sys
import textwrap
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).parent))
import canonical_full_range_historical_decision_data_orchestrator_v100 as owner
from signalforge.runtime.historical_replay.single_date_construction_adapter_v100 import load_point_in_time_chain

OUT = ROOT / 'artifacts/current_run/292_final_full_remaining_multiplier_authority_preflight_v100'
TERMINAL = ROOT / 'artifacts/current_run/terminal_output'
STORAGE = ROOT / 'artifacts/current_run/260_convert_stage02_canonical_authority_lossless_v100/stage02_physical_storage_manifest_v100.jsonl'
CHECKPOINT = OUT / 'progress_checkpoint.json'
SCANNER_REGISTRY = ROOT / 'artifacts/current_run/284_repair_2021_08_11_emb_multiplier_authority_v100/merged_registry_with_emb_continuity_v100.jsonl'

def sha(path):
    return owner.file_sha(path)

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def rows(path):
    with path.open(encoding='utf-8-sig') as stream:
        return [json.loads(line) for line in stream if line.strip()]

def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with tmp.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)

def resolver():
    # Execute only the inspected current owner's authority block, never its runner.
    source = Path(owner.__file__).read_text(encoding='utf-8')
    block = source.split('        resolved_rows = []\n', 1)[1].split('        multiplier_slice_path.write_text', 1)[0]
    code = 'def resolve(required_contracts, multiplier_registry):\n    resolved_rows = []\n' + textwrap.indent(textwrap.dedent(block), '    ') + '    return resolved_rows\n'
    tree = ast.parse(code)
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(tree))
    namespace = {'json': json, 'normalize_contract_key': owner.normalize_contract_key}
    exec(compile(tree, str(Path(owner.__file__)) + ':authority_only', 'exec'), namespace)
    return namespace['resolve']

def audit(required, resolve):
    resolved = resolve(required, SCANNER_REGISTRY)
    missing = sorted(set(required) - {r['contract_identifier'] for r in resolved})
    wrong_multiplier = sum(not math.isfinite(float(r['multiplier'])) or float(r['multiplier']) != float(r.get('standard_multiplier', r['multiplier'])) or float(r['multiplier']) <= 0 for r in resolved)
    wrong_derivation = sum(r.get('derivation_type') != 'ACCEPTED_STANDARD_PRODUCT_RULE' or r.get('standard_adjusted_classification') not in ('STANDARD', 'STANDARD_PRODUCT_CLASS') or not r.get('source_sha256') or not r.get('authority_source') for r in resolved)
    fallback = sum('DEFAULT' in str(r).upper() or 'FALLBACK' in str(r).upper() for r in resolved)
    return dict(required=len(required), resolved=len(resolved), unresolved_contracts=len(missing), missing_roots=sorted({k.split('|')[0] for k in missing}), missing_contracts=missing, wrong_multiplier_count=wrong_multiplier, wrong_derivation_count=wrong_derivation, fallback_default_count=fallback)

def production():
    completed = []
    proofs = {}
    for p in sorted(owner.CHECKPOINT_ROOT.glob('*/18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json')):
        r = read(p)
        assert r['status'] == 'COMPLETE'
        assert sha(Path(r['final_artifact_path'])) == r['final_artifact_sha256']
        completed.append(r['decision_date'])
        proofs[str(p)] = sha(p)
    assert completed == ['2021-08-03', '2021-08-04', '2021-08-05', '2021-08-06', '2021-08-09', '2021-08-10'], completed
    cp = owner.CHECKPOINT_ROOT / '2021-08-11'
    assert not (cp / 'final_historical_decision_artifact.jsonl').exists()
    for p in cp.iterdir():
        if p.is_file():
            proofs[str(p)] = sha(p)
    return proofs

def progress(state, dates):
    records = state['records']
    n = len(records)
    state.update(dates_scanned=n, resume_index=n, last_scanned_decision_date=dates[n-1] if n else None,
                 dates_fully_resolved=sum(r['unresolved_contracts'] == 0 and r['wrong_multiplier_count'] == 0 and r['wrong_derivation_count'] == 0 and r['fallback_default_count'] == 0 for r in records),
                 dates_with_gaps=sum(r['unresolved_contracts'] > 0 for r in records),
                 unique_missing_roots_discovered=sorted({k for r in records for k in r['missing_roots']}))
    for k in ('unresolved_contracts', 'wrong_multiplier_count', 'wrong_derivation_count', 'fallback_default_count'):
        state[k] = sum(r[k] for r in records)
    atomic(CHECKPOINT, state)

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    lock = (OUT / 'scan.lock').open('a+b')
    lock.seek(0)
    if not lock.read(1):
        lock.write(b'0')
        lock.flush()
    lock.seek(0)
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    dates = [d for d in read(owner.SOURCE_INDEX)['calendar']['dates'] if '2021-08-11' <= d <= '2026-08-21' and owner.resolve_session_role(d) == 'CONSTRUCTION_ELIGIBLE']
    assert len(dates) == 1263 and dates == sorted(set(dates))
    storage = rows(STORAGE)
    assert len(storage) == 1317 and all(r['canonical_status'] == 'VERIFIED_COMPRESSED' and (ROOT / r['physical_path']).is_file() for r in storage)
    baseline = production()
    identity = {str(p): sha(p) for p in (Path(__file__), Path(owner.__file__), SCANNER_REGISTRY, owner.SOURCE_INDEX, STORAGE, ROOT / 'src/signalforge/runtime/historical_replay/single_date_construction_adapter_v100.py')}
    resolve = resolver()
    eligible = rows(owner.CHECKPOINT_ROOT / '2021-08-11/surface_valuation_eligible.jsonl')
    required = {leg['contract_id'] for r in eligible for leg in r.get('legs', [])}
    probe = audit(required, resolve)
    assert probe['required'] == probe['resolved'] == 2943 and not any(probe[k] for k in ('unresolved_contracts', 'wrong_multiplier_count', 'wrong_derivation_count', 'fallback_default_count')), probe
    emb = audit({k for k in required if k.startswith('EMB|')}, resolve)
    assert emb['required'] == emb['resolved'] == 160
    chain, stats = load_point_in_time_chain(owner.CHECKPOINT_ROOT / dates[0] / 'historical_option_chain.jsonl.zst', dates[0])
    assert stats['point_in_time_appropriate'], stats
    del chain
    state = read(CHECKPOINT) if CHECKPOINT.exists() else dict(scan_run_identity=str(uuid.uuid4()), records=[], dates_total=1263, identity=identity, production_baseline=baseline, scan_scope='ALL_STAGE02_CONTRACTS_AUTHORITY_SUPERSET', economics_executed=False)
    state.setdefault('authority_bindings', {'multiplier_registry_path': str(SCANNER_REGISTRY), 'multiplier_registry_sha256': sha(SCANNER_REGISTRY), 'stage02_storage_manifest_path': str(STORAGE), 'stage02_storage_manifest_sha256': sha(STORAGE), 'stage02_reader_owner': 'signalforge.runtime.historical_replay.single_date_construction_adapter_v100.load_point_in_time_chain', 'resolver_owner': 'canonical_full_range_historical_decision_data_orchestrator_v100.authority_resolution_block'})
    assert state['identity'] == identity and state['production_baseline'] == baseline, 'resume_input_changed'
    assert [r['decision_date'] for r in state['records']] == dates[:len(state['records'])]
    start = len(state['records'])
    state.update(scan_pid=os.getpid(), status='RUNNING')
    progress(state, dates)
    launch = dict(is_ready=True, decision='FULL_REMAINING_HISTORICAL_MULTIPLIER_AUTHORITY_PREFLIGHT_RESTARTED_AFTER_REBOOT', scan_pid=os.getpid(), dates_total=1263, restart_index=start, durable_progress_checkpoint_path=str(CHECKPOINT), EMB_repair_preserved=True, emb_direct_probes=emb, slice_2021_08_11=probe, stage02_load=stats, production_unchanged=True, completed=6, first_incomplete='2021-08-11', safe_resume='Stage 11 Canonical Valuation', economics_executed=False, Network=False, ThetaData=False, Alpaca=False, blocker_count=0, next_gate='REVIEW_FULL_REMAINING_MULTIPLIER_AUTHORITY_PREFLIGHT_RESULT')
    atomic(OUT / 'launch_result.json', launch)
    TERMINAL.joinpath('compact_result.txt').write_text('\n'.join(f'{k}: {v}' for k,v in launch.items() if not isinstance(v,dict))+'\n', encoding='utf-8')
    TERMINAL.joinpath('errors.txt').write_text('none\n', encoding='utf-8')
    TERMINAL.joinpath('run_console.txt').write_text('Authority-only scan launched; per-date atomic checkpoints; no economics.\n', encoding='utf-8')
    storage_by_date = {r['decision_date']: r for r in storage}
    for d in dates[start:]:
        p = owner.CHECKPOINT_ROOT / d / 'historical_option_chain.jsonl.zst'
        assert sha(p) == storage_by_date[d]['stored_sha256'], 'stage02_sha_changed:' + d
        chain, stats = load_point_in_time_chain(p, d)
        assert stats['point_in_time_appropriate'], stats
        required = {r['contract_id'] for values in chain.values() for r in values}
        del chain
        result = audit(required, resolve)
        result.update(decision_date=d, stage02_sha256=stats['sha256'])
        atomic(OUT / 'dates' / (d + '.json'), result)
        result.pop('missing_contracts')
        state['records'].append(result)
        progress(state, dates)
    assert production() == baseline
    assert all(sha(Path(p)) == h for p,h in identity.items())
    state['status'] = 'COMPLETE'
    progress(state, dates)
    gaps = any(state[k] for k in ('unresolved_contracts','wrong_multiplier_count','wrong_derivation_count','fallback_default_count'))
    atomic(OUT / 'result.json', dict(is_ready=not gaps, decision='AUTHORITY_PREFLIGHT_GAPS_FOUND' if gaps else 'AUTHORITY_PREFLIGHT_COMPLETE', blocker_count=int(gaps), economics_executed=False, production_unchanged=True, checkpoint=str(CHECKPOINT)))
    TERMINAL.joinpath('compact_result.txt').write_text((OUT/'result.json').read_text(), encoding='utf-8')
    TERMINAL.joinpath('errors.txt').write_text('Authority gaps: see checkpoint\n' if gaps else 'none\n', encoding='utf-8')

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        atomic(OUT/'failure.json', dict(is_ready=False, decision='AUTHORITY_PREFLIGHT_BLOCKED', blocker_count=1, error=str(exc), economics_executed=False))
        TERMINAL.joinpath('compact_result.txt').write_text((OUT/'failure.json').read_text(), encoding='utf-8')
        TERMINAL.joinpath('errors.txt').write_text(str(exc)+'\n', encoding='utf-8')
        raise
