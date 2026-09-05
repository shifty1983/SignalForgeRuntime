from __future__ import annotations
import argparse, json, os
from pathlib import Path

VERSION='1.0.5'
MARK='<!-- SIGNALFORGE_PERMANENT_DATA_ACQUISITION_V105_ACCEPTED -->'
BLOCK={
 'artifact_type':'signalforge_permanent_data_acquisition_workflow_lock',
 'version':VERSION,'status':'accepted_operational','accepted_date':'2026-08-27','decision':'DATA_ACQUISITION_READY',
 'retention_policy':'canonical_files_plus_exactly_one_current_run',
 'operating_boundary':{'begins':'completed_session_data_acquisition','ends':'DATA_ACQUISITION_READY','does_not_run':['options_normalization','fred_regime_derivation','asset_behavior_derivation','unified_state','forecast','opportunity','construction']},
 'daily_information_rule':'Only information available by end of session T may influence the decision package for execution in session T+1.',
 'universe':{'accepted_research_symbol_count':193,'excluded_symbols':['GLDM'],'exclusion_reason':'absent_from_certified_option_observation_universe'},
 'sources':{
   'fred':{'status':'operational','transport':'official_FRED_API','point_in_time_rule':'realtime_start=realtime_end=decision_date','incremental_authority':'data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/fred_data/fred_point_in_time_authority_v100'},
   'market_price':{'status':'operational','transport':'Yahoo_Finance_chart_v8','incremental_authority':'data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/market_price/market_price_incremental_authority_v100'},
   'options':{'status':'operational','transport':'existing_certified_ThetaClient','raw_authority':'data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/options_data/thetadata_option_observation_authority_v1571','historical_request_policy':'v1.0.2_wildcard_first','current_day_request_policy':'v1.0.5_ThetaClient_explicit_expiration_adapter_when_required','persistence_finalization_certification':'v1.0.2_unchanged','observation_checkpoint_et':'15:45','early_close_rule':'min(15:45, exchange_close_minus_15_minutes)'}},
 'acceptance_evidence':{
   'historical_options_dataset':{'ready_lock':'option_dataset_ready_for_research_v1577a.json','decision':'OPTION_DATASET_READY_FOR_RESEARCH','provider_state_rows':760806,'provider_no_data_states':11830,'physical_global_accounting_delta':0,'normalized_duplicate_keys':0,'blocker_count':0},
   'current_day_full_universe_2026_08_27':{'symbol_count':193,'expected_option_stream_states':579,'provider_failures':0,'nonterminal_states':0,'cert_mismatches':0,'blocker_count':0,'options_wall_minutes':23.50,'total_acquisition_wall_minutes':23.73,'decision':'DATA_ACQUISITION_READY'},
   'catchup_2026_08_25_through_2026_08_27':{'fred_sessions':3,'fred_series_per_session':20,'market_symbol_date_states':579,'option_stream_states':1737,'provider_failures':0,'nonterminal_states':0,'cert_mismatches':0,'blocker_count':0,'decision':'DATA_ACQUISITION_READY'}},
 'next_stage':{'name':'incremental_downstream_state_handoff','sequence':['options_raw_to_incremental_normalized_authority','fred_point_in_time_to_incremental_regime_derivation','market_price_to_incremental_asset_behavior','option_state','unified_state','forecast_v1_4_8','opportunity_v1_5_19','construction'],'first_build':'options_raw_to_incremental_normalized_authority'}
}
LEDGER='''<!-- SIGNALFORGE_PERMANENT_DATA_ACQUISITION_V105_ACCEPTED -->
## 2026-08-27 - Permanent data acquisition v1.0.5 accepted

Status: CLOSED / OPERATIONAL

Decision: DATA_ACQUISITION_READY

Permanent acquisition contract:
- Universe: 193 accepted research symbols.
- GLDM remains excluded because it is absent from the certified option observation universe.
- Retention remains canonical files plus exactly one replaceable current run.
- Acquisition ends at DATA_ACQUISITION_READY. It does not run normalization, State, Forecast, Opportunity, or Construction.

Source transports:
- FRED: official FRED API with point-in-time `realtime_start = realtime_end = decision/session date`.
- Market Price: Yahoo Finance chart v8 incremental daily transport.
- Options: existing certified ThetaClient transport only.
- Historical Options requests retain permanent v1.0.2 wildcard-first behavior.
- Current-day Options requests use the v1.0.5 ThetaClient explicit-expiration adapter where ThetaData requires an expiration.
- Options persistence, rollback-safe finalization, receipts, request-state DB, and incremental physical certification remain the proven v1.0.2 machinery.
- Frozen Options quote checkpoint remains 15:45 ET; early closes use `min(15:45, close - 15 minutes)`.

Historical Options authority remains closed green:
- OPTION_DATASET_READY_FOR_RESEARCH.
- Provider-state matrix: 760,806 rows.
- Preserved provider-no-data states: 11,830.
- Physical global accounting delta: 0.
- Normalized duplicate keys: 0.
- Blockers: 0.

Full current-day production proof - 2026-08-27:
- 193 symbols.
- 579 expected Options stream states.
- Provider failures: 0.
- Nonterminal states: 0.
- Certification mismatches: 0.
- Blockers: 0.
- Options wall time: 23.50 minutes.
- Total acquisition wall time: 23.73 minutes.
- Decision: DATA_ACQUISITION_READY.

Bounded catch-up proof - 2026-08-25 through 2026-08-27:
- FRED: 3 sessions x 20 series.
- Market Price: 579 symbol/date states.
- Options: 1,737 stream states.
- Provider failures: 0.
- Nonterminal states: 0.
- Certification mismatches: 0.
- Blockers: 0.
- Decision: DATA_ACQUISITION_READY.

Daily information invariant:
Only information available by end of session T may influence the session-T decision package intended for execution in session T+1.

Next workflow boundary:
DATA_ACQUISITION_READY
-> Options RAW incremental normalization using frozen v1.5.76 semantics and the OI timestamp-duplicate rule
-> incremental FRED regime derivation
-> incremental Market Price asset behavior
-> Option State
-> Unified State
-> frozen Forecast v1.4.8
-> Opportunity v1.5.19
-> Construction

Acquisition performance testing and provider-path discovery are closed unless future daily operation violates this accepted contract.
'''

def atomic(path,text):
    tmp=path.with_name(path.name+'.next'); tmp.write_text(text,encoding='utf-8'); os.replace(tmp,path)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--repository-root',required=True); a=ap.parse_args()
    cur=Path(a.repository_root).resolve()/'workflow'/'current'; cp=cur/'workflow_contract.json'; lp=cur/'workflow_ledger.md'
    for p in (cp,lp):
        if not p.exists(): raise RuntimeError(f'Required workflow authority missing: {p}')
    c0=cp.read_text(encoding='utf-8-sig'); l0=lp.read_text(encoding='utf-8-sig')
    c=json.loads(c0)
    if not isinstance(c,dict): raise RuntimeError('workflow_contract.json root must be a JSON object')
    cc=c.get('permanent_data_acquisition')!=BLOCK; c['permanent_data_acquisition']=BLOCK; ctext=json.dumps(c,indent=2,ensure_ascii=True)+'\n'
    lc=MARK not in l0; ltext=l0 if not lc else l0+('' if l0.endswith('\n') else '\n')+'\n'+LEDGER
    json.loads(ctext)
    b1=cur/'.workflow_contract.pre_v105_update.tmp'; b2=cur/'.workflow_ledger.pre_v105_update.tmp'; b1.write_text(c0,encoding='utf-8'); b2.write_text(l0,encoding='utf-8')
    try:
        if cc: atomic(cp,ctext)
        if lc: atomic(lp,ltext)
        if json.loads(cp.read_text(encoding='utf-8-sig')).get('permanent_data_acquisition')!=BLOCK: raise RuntimeError('contract physical validation failed')
        if MARK not in lp.read_text(encoding='utf-8-sig'): raise RuntimeError('ledger physical validation failed')
    except Exception:
        atomic(cp,c0); atomic(lp,l0); raise
    finally:
        for p in (b1,b2):
            try:p.unlink()
            except FileNotFoundError:pass
    print('\n--- workflow/current acquisition v1.0.5 update ---')
    print(f'workflow contract:  {cp}\n  changed:          {cc}\n  acquisition:      accepted_operational\n  version:          {VERSION}\n  decision:         DATA_ACQUISITION_READY')
    print(f'workflow ledger:    {lp}\n  changed:          {lc}\n  acceptance entry: present')
    print('next stage:         incremental_downstream_state_handoff')
    print('first build:        options_raw_to_incremental_normalized_authority')
    print('decision:           WORKFLOW_CURRENT_UPDATED')
if __name__=='__main__': main()
