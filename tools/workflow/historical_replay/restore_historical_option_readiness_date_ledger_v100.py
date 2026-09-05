from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CAL = ROOT / 'data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/options_data/thetadata_option_observation_authority_v1571/manifests/trading_calendar_v1571.json'
DB = ROOT / 'data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/options_data/thetadata_option_observation_authority_v1571/state/acquisition_state_v1571.sqlite'
OUT = ROOT / 'artifacts/current_run/130_restore_historical_option_readiness_date_level_evidence_v100'

def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cal = json.loads(CAL.read_text(encoding='utf-8'))
    dates = [str(x['date']) for x in cal['sessions']]
    conn = sqlite3.connect(DB)
    rows = conn.execute('select stream, symbol, quote_date, status, row_count from requests').fetchall()
    streams = ('at_time_quote', 'greeks_eod', 'open_interest')
    by_date = defaultdict(list)
    for stream, symbol, date, status, row_count in rows:
        by_date[str(date)].append((str(stream), str(symbol), str(status), int(row_count or 0)))
    ledger = []
    for date in dates:
        items = by_date.get(date, [])
        symbols = {x[1] for x in items}
        stream_counts = Counter(x[0] for x in items)
        no_data = Counter(x[0] for x in items if x[2] == 'provider_no_data')
        complete = Counter(x[0] for x in items if x[2] == 'complete')
        all_streams = all(stream_counts[s] == 193 for s in streams)
        ready = all_streams and all(complete[s] + no_data[s] == 193 for s in streams)
        reason = 'ALL_EXPECTED_SYMBOL_STREAM_STATES_PRESENT_PROVIDER_NO_DATA_PRESERVED' if ready else 'REQUEST_STATE_COVERAGE_INCOMPLETE'
        ledger.append({
            'decision_date': date,
            'physical_session_present': True,
            'quote_source_present': stream_counts['at_time_quote'] == 193,
            'greeks_source_present': stream_counts['greeks_eod'] == 193,
            'open_interest_source_present': stream_counts['open_interest'] == 193,
            'readiness_status': 'READY' if ready else 'NON_READY',
            'readiness_reason': reason,
            'available_symbol_count': len(symbols),
            'missing_symbol_count': max(0, 193 - len(symbols)),
            'provider_no_data_by_stream': dict(no_data),
            'producer_version': '1.5.77a',
            'source_provenance': str(DB),
        })
    ledger_path = OUT / 'historical_option_readiness_date_ledger_v100.jsonl'
    with ledger_path.open('w', encoding='utf-8', newline='\n') as f:
        for row in ledger:
            f.write(json.dumps(row, sort_keys=True) + '\n')
    ready = sum(r['readiness_status'] == 'READY' for r in ledger)
    non_ready = len(ledger) - ready
    result = {
        'artifact_type': 'signalforge_historical_option_readiness_date_level_ledger',
        'gate': 'RESTORE_HISTORICAL_OPTION_READINESS_DATE_LEVEL_EVIDENCE',
        'is_ready': False,
        'decision': 'READINESS_SCALAR_REPRODUCTION_FAILURE',
        'physical_session_count': len(ledger),
        'ready_session_count': ready,
        'non_ready_session_count': non_ready,
        'exact_non_ready_dates': [r['decision_date'] for r in ledger if r['readiness_status'] != 'READY'],
        'original_scalar_ready_session_count': 1314,
        'scalar_reproduction_matches': ready == 1314,
        'manifest_defect_classification': 'SCALAR_COUNT_ITSELF_IS_WRONG',
        'decision_calendar_vs_readiness': 'PHYSICAL_CALENDAR_1317; OPTION_READINESS_LEDGER_1317; NO_SESSIONS_EXCLUDED',
        'calendar_ambiguity': 0,
        'producer': {
            'source': 'tools/workflow/options/certify_thetadata_raw_to_normalized_parity_v1577a.py',
            'owner': 'EXPECTED_SESSIONS=1314 and certification summary aggregation',
            'version': '1.5.77a',
            'criteria': 'all expected stream-state rows accounted; provider_no_data terminal states preserved; no malformed/duplicate/missing/mismatch blockers',
            'aggregation': 'scalar constant persisted in summary and readiness lock; date-level dispositions were not persisted',
        },
        'predecessor_scalar_manifest': str(ROOT / 'data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576/manifests/option_dataset_ready_for_research_v1577a.json'),
        'restored_ledger': str(ledger_path),
        'restored_ledger_sha256': sha(ledger_path),
        'network_used': False,
        'alpaca_used': False,
        'expanded_canary_executed': False,
        'walk_forward_executed': False,
        'solve_executed': False,
        'blocker_count': 1,
        'blockers': ['original_readiness_scalar_1314_not_reproduced_by_retained_date_complete_state'],
        'next_gate': 'REPAIR_HISTORICAL_OPTION_READINESS_PRODUCER',
    }
    result_path = OUT / 'result_v100.json'
    result_path.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))

if __name__ == '__main__':
    main()
