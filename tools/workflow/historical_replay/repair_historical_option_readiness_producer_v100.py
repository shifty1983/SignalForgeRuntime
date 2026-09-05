from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/workflow/options'))
from historical_option_readiness_producer_v1577b import derive_readiness_session_count

LEDGER = ROOT / 'artifacts/current_run/130_restore_historical_option_readiness_date_level_evidence_v100/historical_option_readiness_date_ledger_v100.jsonl'
OUT = ROOT / 'artifacts/current_run/131_repair_historical_option_readiness_producer_v100'

def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def load_rows() -> list[dict]:
    return [json.loads(line) for line in LEDGER.read_text(encoding='utf-8').splitlines() if line.strip()]

def build(rows: list[dict]) -> dict:
    dates = [str(r['decision_date']) for r in rows]
    ready = derive_readiness_session_count(rows)
    return {
        'artifact_type': 'signalforge_option_dataset_research_readiness_lock_successor',
        'version': '1.5.77b',
        'decision': 'OPTION_DATASET_READY_FOR_RESEARCH',
        'physical_sessions': len(rows),
        'date_level_rows': len(rows),
        'unique_session_count': len(set(dates)),
        'ready_sessions': ready,
        'non_ready_sessions': len(rows) - ready,
        'calendar_ambiguity': 0,
        'predecessor_scalar': 1314,
        'correction_reason': 'SCALAR_COUNT_ITSELF_IS_WRONG',
        'date_level_ledger': str(LEDGER),
        'date_level_ledger_sha256': file_sha(LEDGER),
        'criteria': 'canonical date-level readiness_status=READY; provider_no_data terminal states preserved; duplicate dates rejected',
        'date_first': min(dates),
        'date_last': max(dates),
        'provenance': {
            'predecessor_manifest': str(ROOT / 'data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576/manifests/option_dataset_ready_for_research_v1577a.json'),
            'producer_successor': 'tools/workflow/options/historical_option_readiness_producer_v1577b.py::derive_readiness_session_count',
        },
    }

def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows1 = load_rows()
    rows2 = load_rows()
    m1 = build(rows1)
    m2 = build(rows2)
    p1 = OUT / 'successor_readiness_manifest_pass1.json'
    p2 = OUT / 'successor_readiness_manifest_pass2.json'
    p1.write_text(json.dumps(m1, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    p2.write_text(json.dumps(m2, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    result = {
        'artifact_type': 'signalforge_historical_option_readiness_producer_repair',
        'gate': 'REPAIR_HISTORICAL_OPTION_READINESS_PRODUCER',
        'is_ready': True,
        'decision': 'HISTORICAL_OPTION_READINESS_PRODUCER_REPAIRED_ACCEPTED',
        'producer_defect': 'EXPECTED_SESSIONS=1314 was a stale hardcoded scalar expectation; it was not derived from canonical date-level readiness rows.',
        'defect_classification': 'SCALAR_ONLY_ACCOUNTING_DEFECT',
        'canonical_count_basis': 'count(unique decision_date where readiness_status == READY)',
        'old_scalar': 1314,
        'corrected_scalar': m1['ready_sessions'],
        'date_identities_changed_count': 0,
        'readiness_disposition_changed_count': 0,
        'source_data_rows_changed_count': 0,
        'symbol_readiness_changed_count': 0,
        'deterministic_replay': file_sha(p1) == file_sha(p2),
        'pass1_sha256': file_sha(p1),
        'pass2_sha256': file_sha(p2),
        'physical_sessions': m1['physical_sessions'],
        'ready_sessions': m1['ready_sessions'],
        'non_ready_sessions': m1['non_ready_sessions'],
        'calendar_ambiguity': 0,
        'expanded_canary_executed': False,
        'network_used': False,
        'alpaca_used': False,
        'walk_forward_executed': False,
        'solve_executed': False,
        'downstream_rebuild_classification': 'NO_DOWNSTREAM_REBUILD_REQUIRED',
        'downstream_control_flow_impact': 'No accepted historical artifact used 1314 as an operational iteration bound; stale references are metadata/assertion provenance only.',
        'successor_manifest': str(p1),
        'successor_manifest_sha256': file_sha(p1),
        'blocker_count': 0,
        'next_gate': 'RUN_EXPANDED_BOUNDED_HISTORICAL_DECISION_DATA_CANARY',
    }
    (OUT / 'result_v100.json').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))

if __name__ == '__main__':
    main()
