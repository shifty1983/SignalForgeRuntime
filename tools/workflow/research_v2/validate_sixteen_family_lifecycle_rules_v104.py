"""Independent package-564/565 identity and lifecycle result validator v1.0.1."""
from __future__ import annotations
import collections,datetime as dt,json
from pathlib import Path
from datetime import date,time
from zoneinfo import ZoneInfo
from tools.workflow.research_v2 import replay_sixteen_family_lifecycle_rules_v104 as replay
from tools.workflow.owner_authorization import sixteen_family_lifecycle_policy_acceptance_v100 as policy
from tools.workflow.owner_authorization import sixteen_family_lifecycle_source_qualification_v104 as source
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as calendar_base
NY=ZoneInfo('America/New_York')

def _sha(path):
    import hashlib
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
def _verify_manifest(package):
    p=package/'evidence_manifest_v100.json';m=json.loads(p.read_text(encoding='utf-8-sig'))
    for rel,e in m['files'].items():
        f=package/rel
        if not f.is_file() or f.stat().st_size!=e['bytes'] or _sha(f)!=e['sha256']:raise RuntimeError('INDEPENDENT_PREDECESSOR_HASH_MISMATCH:'+str(f))
    return _sha(p)
def _unique(rows,key,label):
    indexed={}
    for row in rows:
        k=key(row)
        if k in indexed:raise RuntimeError('INDEPENDENT_DUPLICATE_'+label+':'+str(k))
        indexed[k]=row
    return indexed
def _window_sessions(w):
    values=w.get('precommitted_observation_sessions')
    if not isinstance(values,list) or values!=sorted(values) or len(values)!=len(set(values)):raise RuntimeError('INDEPENDENT_WINDOW_SESSION_INVALID')
    if w.get('source_session_count')!=len(values) or w.get('window_sessions_observed')!=len(values):raise RuntimeError('INDEPENDENT_WINDOW_COUNT_INVALID')
    if not values and w.get('window_status')!='RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT':raise RuntimeError('INDEPENDENT_EMPTY_WINDOW_NOT_CENSORED')
    if values and values[0]<=w.get('D_plus_1_session',''):raise RuntimeError('INDEPENDENT_WINDOW_CHRONOLOGY_INVALID')
    return values

def _validate_d1_quote_evidence(legs, session, expirations):
    """Independent D+1 check: unavailable legs have dispositions, not timestamps."""
    expected=set(expirations); ids=[x.get('contract_identifier') for x in legs]
    if len(ids)!=len(expected) or len(ids)!=len(set(ids)) or set(ids)!=expected:
        raise RuntimeError('INDEPENDENT_D1_CONTRACT_IDENTITY_FAILURE')
    cutoff=dt.datetime.combine(date.fromisoformat(session),time(15,45),tzinfo=NY)
    dispositions=[]
    for q in legs:
        contract=q['contract_identifier']; status=q.get('status'); source_row=q.get('source_chain_record') or {}
        if status=='MISSING_EXACT_CONTRACT':
            if any(q.get(name) is not None for name in ('quote_timestamp','observation_session','source_row_sha256','source_chain_record','bid','ask','midpoint')):
                raise RuntimeError('INDEPENDENT_D1_MISSING_STATUS_CONTRADICTS_QUOTE')
            expired=date.fromisoformat(expirations[contract])<date.fromisoformat(session)
            dispositions.append({'contract_identifier':contract,
              'source_observation_status':status,
              'status':'EXPIRED_BEFORE_D1' if expired else 'MISSING_EXACT_CONTRACT',
              'source_partition_status':q.get('source_partition_integrity',{}).get('status')})
            continue
        if status!='AVAILABLE': raise RuntimeError('INDEPENDENT_D1_INVALID_QUOTE_STATUS:'+str(status))
        if not source_row or source_row.get('contract_id')!=contract: raise RuntimeError('INDEPENDENT_D1_SOURCE_CONTRACT_FAILURE')
        source_dates=[source_row.get('decision_date'),source_row.get('observation_date'),source_row.get('quote_date')]
        if any(x!=session for x in source_dates) or (q.get('observation_session') is not None and q.get('observation_session')!=session):
            raise RuntimeError('INDEPENDENT_D1_WRONG_SESSION')
        integrity=q.get('source_partition_integrity',{})
        if (not q.get('source_row_sha256') or not integrity.get('sha256') or
            integrity.get('status')!='PHYSICAL_PARTITION_HASH_VERIFIED' or
            source_row.get('quote_timestamp')!=q.get('quote_timestamp') or
            float(source_row.get('bid'))!=float(q.get('bid')) or
            float(source_row.get('ask'))!=float(q.get('ask')) or
            float(source_row.get('mid_price'))!=float(q.get('midpoint'))):
            raise RuntimeError('INDEPENDENT_D1_SOURCE_ROW_BINDING_FAILURE')
        ts=dt.datetime.fromisoformat(q['quote_timestamp'])
        if ts.tzinfo is None or ts.astimezone(NY).date().isoformat()!=session or ts.astimezone(NY)>cutoff:
            raise RuntimeError('INDEPENDENT_D1_ASOF_CHRONOLOGY_FAILURE')
        bid,ask,mid=float(q['bid']),float(q['ask']),float(q['midpoint'])
        if min(bid,ask,mid)<0 or ask<bid or abs(mid-(bid+ask)/2)>1e-8: raise RuntimeError('INDEPENDENT_D1_PRICE_FAILURE')
        dispositions.append({'contract_identifier':contract,'status':'AVAILABLE',
          'quote_timestamp':q['quote_timestamp'],'source_row_sha256':q.get('source_row_sha256'),
          'source_partition_sha256':q.get('source_partition_integrity',{}).get('sha256')})
    values=[x['status'] for x in dispositions]
    aggregate=('ALL_LEGS_AVAILABLE' if all(x=='AVAILABLE' for x in values) else
      'EXPIRED_OR_LIFECYCLE_BLOCKED' if any(x=='EXPIRED_BEFORE_D1' for x in values) else
      'PARTIAL_D1_QUOTES' if any(x=='AVAILABLE' for x in values) else 'D1_QUOTES_UNAVAILABLE')
    return {'aggregate_status':aggregate,'leg_dispositions':dispositions}

def validate(payload=None):
    pol=policy.verify(); src=source.verify()
    if pol.get('decision')!='APPROVE' or src.get('decision')!='APPROVE': raise RuntimeError('OWNER_DECISIONS_NOT_APPROVED')
    _verify_manifest(replay.P563);_verify_manifest(replay.P564);_verify_manifest(replay.P565)
    read=lambda p:replay.readj(p)
    readjl=lambda p:replay.readjl(p)
    outdir=replay.OUT
    if payload is None:
        outcomes=readjl(outdir/'lifecycle_outcomes_v104.jsonl');daily=readjl(outdir/'daily_observations_v104.jsonl')
        result=read(outdir/'result_v104.json')
    else:
        outcomes=payload['outcomes'];daily=payload['daily_observations'];result=payload.get('result',{})
    frozen=readjl(replay.FROZEN); fkeys={(x['candidate_key'],x['scenario']) for x in frozen}; candidates_frozen={x['candidate_key'] for x in frozen}
    if len(frozen)!=495 or len(fkeys)!=495 or len(candidates_frozen)!=99: raise RuntimeError('FROZEN_COHORT_CORRUPT')
    lifecycles=readjl(replay.P565/'lifecycle_outcomes_v100.jsonl')
    oldindex=_unique(lifecycles,lambda x:(x['candidate_key'],x['scenario']),'LIFECYCLE')
    candidates=[];scenarios=[]
    for dp in sorted((replay.P563/'date_partitions_v100').iterdir()):
        candidates.extend(readjl(dp/'candidate_evidence.jsonl'));scenarios.extend(readjl(dp/'scenario_results.jsonl'))
    cindex=_unique(candidates,lambda x:x['candidate_identity']['candidate_key'],'CANDIDATE')
    sindex=_unique(scenarios,lambda x:(x['candidate_key'],x['scenario']),'SCENARIO')
    wins=readjl(replay.P564/'candidate_window_cohort_v100.jsonl')
    windex=_unique(wins,lambda x:x['candidate_key'],'WINDOW')
    if len(windex)!=395 or not candidates_frozen.issubset(windex): raise RuntimeError('WINDOW_IDENTITY_COVERAGE_FAILURE')
    ws={k:_window_sessions(v) for k,v in windex.items()}
    session_rows=readjl(replay.P565/'candidate_session_observations_v100.jsonl')
    session_index=_unique(session_rows,lambda x:(x['candidate_key'],x['observation_session']),'SESSION')
    expected_session_ids={(k,s) for k,ss in ws.items() for s in ss}
    if set(session_index)!=expected_session_ids: raise RuntimeError('SOURCE_CANDIDATE_SESSION_IDENTITY_MISMATCH')
    daily_source=readjl(replay.P565/'daily_scenario_observations_v100.jsonl')
    daily_source_index=_unique(daily_source,lambda x:(x['candidate_key'],x['scenario'],x['observation_session']),'SOURCE_DAILY')
    if set(sindex)!={(x['candidate_key'],x['scenario']) for x in lifecycles}: raise RuntimeError('SOURCE_SCENARIO_IDENTITY_MISMATCH')
    expected_source_daily={(k,sc,d) for k,sc in sindex for d in ws[k]}
    if set(daily_source_index)!=expected_source_daily: raise RuntimeError('SOURCE_DAILY_IDENTITY_MISMATCH')
    expected_pairs=fkeys
    expected_outcomes=expected_pairs
    outindex=_unique(outcomes,lambda x:(x['candidate_key'],x['scenario']),'OUTPUT_SCENARIO')
    if set(outindex)!=expected_outcomes or len(outcomes)!=495: raise RuntimeError('OUTPUT_SCENARIO_IDENTITY_MISMATCH')
    out_daily_index=_unique(daily,lambda x:(x['candidate_key'],x['scenario'],x['observation_session']),'OUTPUT_DAILY')
    expected_selected_daily={(k,sc,d) for k,sc in expected_pairs for d in ws[k]}
    if set(out_daily_index)!=expected_selected_daily: raise RuntimeError('OUTPUT_DAILY_IDENTITY_MISMATCH')
    if len(session_index)!=sum(len(x) for x in ws.values()) or len(daily_source_index)!=sum(len(ws[k]) for k,sc in sindex): raise RuntimeError('SOURCE_DERIVED_CARDINALITY_MISMATCH')
    supported=calendar_base.supported_sessions()
    calendar=read(replay.P565/'source_bindings_v100.json')
    if len(supported)!=calendar.get('supported_calendar_session_count') or replay.hashlib.sha256((json.dumps(supported,separators=(',',':'))+'\n').encode()).hexdigest()!=calendar.get('supported_calendar_digest_sha256'):
        raise RuntimeError('SUPPORTED_CALENDAR_IDENTITY_MISMATCH')
    signal_counts=collections.Counter(); transitions=collections.Counter(); terminal_counts=collections.Counter()
    for pair in sorted(expected_pairs):
        key,scenario=pair;o=outindex[pair];old=oldindex[pair];cand=cindex[key];d1row=sindex[pair];w=windex[key]
        if old.get('terminal_disposition')!='UNSUPPORTED_MANAGEMENT_POLICY' or o.get('prior_terminal_disposition')!='UNSUPPORTED_MANAGEMENT_POLICY': raise RuntimeError('PRIOR_UNSUPPORTED_DISPOSITION_CHANGED')
        ident=cand['candidate_identity'];legs=cand['parent_candidate']['legs']
        if o.get('strategy_family')!=ident['strategy_family'] or o.get('decision_date')!=ident['decision_date'] or o.get('D_plus_1_session')!=ident['D_plus_1_session']: raise RuntimeError('PARENT_CANDIDATE_IDENTITY_CHANGED')
        if o.get('candidate_window_status')!=w.get('window_status'): raise RuntimeError('WINDOW_CENSOR_STATUS_CHANGED')
        expected_sess=ws[key]
        if [x['observation_session'] for x in o['daily_observation_history']]!=expected_sess or o.get('session_count')!=len(expected_sess): raise RuntimeError('OUTPUT_HISTORY_NOT_WINDOW_DERIVED')
        if o['source_provenance'].get('date_D_candidate_evidence_digest')!=replay.digest(cand) or o['source_provenance'].get('date_D1_scenario_source_digest')!=replay.digest(d1row): raise RuntimeError('D_OR_D1_PROVENANCE_DIGEST_MISMATCH')
        expected_contracts={x['contract_id'] for x in legs}
        dquotes=cand.get('D_quote_legs',[])
        if {x.get('contract_identifier') for x in dquotes}!=expected_contracts or len(dquotes)!=len(expected_contracts): raise RuntimeError('DATE_D_CONTRACT_IDENTITY_FAILURE')
        cutoff=dt.datetime.combine(date.fromisoformat(ident['decision_date']),time(15,45),tzinfo=NY)
        for q in dquotes:
            qr=q.get('source_chain_record',{})
            if q.get('status') not in ('AVAILABLE','INVALID_BID_ASK_OR_MIDPOINT') or (qr and qr.get('contract_id')!=q.get('contract_identifier')): raise RuntimeError('DATE_D_SOURCE_CONTRACT_FAILURE')
            ts=dt.datetime.fromisoformat(q['quote_timestamp'])
            if ts.tzinfo is None or ts.astimezone(NY).date().isoformat()!=ident['decision_date'] or ts.astimezone(NY)>cutoff: raise RuntimeError('DATE_D_ASOF_CHRONOLOGY_FAILURE')
            bid,ask,mid=float(q['bid']),float(q['ask']),float(q['midpoint'])
            valid=min(bid,ask,mid)>=0 and ask>=bid and abs(mid-(bid+ask)/2)<=1e-8
            if q.get('status')=='AVAILABLE' and not valid: raise RuntimeError('DATE_D_PRICE_INVALID')
            if q.get('status')=='INVALID_BID_ASK_OR_MIDPOINT' and valid: raise RuntimeError('DATE_D_INVALID_DISPOSITION_CONTRADICTS_PRICE')
        expected_d1=calendar_base.next_session(ident['decision_date'],supported)
        if ident['D_plus_1_session']!=expected_d1: raise RuntimeError('MAPPED_D1_SESSION_MISMATCH')
        d1_expected=_validate_d1_quote_evidence(cand.get('D1_quote_legs',[]),expected_d1,
          {x['contract_id']:x['expiration'] for x in legs})
        if o.get('date_D1_quote_aggregate_status')!=d1_expected['aggregate_status'] or o.get('date_D1_quote_leg_dispositions')!=d1_expected['leg_dispositions']:
            raise RuntimeError('OUTPUT_D1_AVAILABILITY_DISPOSITION_MISMATCH')
        if o['source_provenance'].get('date_D1_quote_aggregate_status')!=d1_expected['aggregate_status'] or o['source_provenance'].get('date_D1_quote_leg_dispositions')!=d1_expected['leg_dispositions']:
            raise RuntimeError('PROVENANCE_D1_AVAILABILITY_DISPOSITION_MISMATCH')
        entry=d1row.get('D_package_cashflow_limit_premium_units')
        entry_ok=entry is not None and float(entry)>0 and d1row.get('classification_with_inside_spread_assumption') in {'MODELED_MARKETABLE_AT_D1_SNAPSHOT','MODELED_INSIDE_SPREAD_FILL_ASSUMED'}
        expected_entry_disposition=replay.entry_reference_disposition(d1row)
        if o.get('entry_reference_status')!=expected_entry_disposition:raise RuntimeError('ENTRY_REFERENCE_DISPOSITION_MISMATCH')
        expected_entry_value=float(entry) if entry_ok else None
        if o.get('modeled_entry_reference_premium_units')!=expected_entry_value:raise RuntimeError('ENTRY_REFERENCE_VALUE_MISMATCH')
        expected_events=[]
        for session in expected_sess:
            od=out_daily_index[(key,scenario,session)]; sd=session_index[(key,session)]; dd=daily_source_index[(key,scenario,session)]
            if od.get('source_candidate_session_digest')!=replay.digest(sd) or od.get('source_daily_observation_digest')!=replay.digest(dd): raise RuntimeError('SOURCE_ROW_DIGEST_MISMATCH')
            if od.get('leg_observations')!=sd.get('leg_observations'): raise RuntimeError('LEG_OBSERVATION_MUTATION')
            if not (ident['decision_date']<ident['D_plus_1_session']<session): raise RuntimeError('OBSERVATION_CHRONOLOGY_FAILURE')
            exp_signals=[]; ev=od.get('signal_evaluation')
            if entry_ok and sd.get('candidate_mark_status')=='COMPLETE_PACKAGE_MARK':
                for q in sd.get('leg_observations',[]):
                    ts=dt.datetime.fromisoformat(q['quote_timestamp']);cutoff=dt.datetime.combine(date.fromisoformat(session),time(15,45),tzinfo=NY)
                    if ts.tzinfo is None or ts.astimezone(NY).date().isoformat()!=session or ts.astimezone(NY)>cutoff: raise RuntimeError('SUBSEQUENT_ASOF_CUTOFF_FAILURE')
                    if not q.get('source_row_sha256') or not q.get('source_checkpoint_physical_sha256'): raise RuntimeError('SUBSEQUENT_SOURCE_HASH_MISSING')
                debit=float(entry);mark=float(sd['signed_quote_side_mark_premium_units']);gain=mark-debit;family=ident['strategy_family']
                if family.endswith('butterfly'):
                    ranked=sorted(legs,key=lambda z:float(z['strike']));outer=min(float(ranked[0]['quantity']),float(ranked[-1]['quantity']))
                    max_profit=max((float(ranked[-1]['strike'])-float(ranked[1]['strike']))*outer-debit,0.0)
                    target_gain=.5*max_profit
                else: target_gain=.5*debit
                if gain>=target_gain:exp_signals.append('PROFIT_TARGET_OBSERVED_AT_EOD')
                if gain<=-.5*debit:exp_signals.append('STOP_THRESHOLD_OBSERVED_AT_EOD')
                exp_dte=min((date.fromisoformat(z['expiration'])-date.fromisoformat(session)).days for z in legs)
                if exp_dte<=7:exp_signals.append('DTE_THRESHOLD_OBSERVED_AT_EOD')
                if ev is None:raise RuntimeError('VALID_MARK_MISSING_SIGNAL_EVALUATION')
                if family.endswith('butterfly') and ev.get('butterfly_debit_target_sensitivity_triggered')!=(gain>=.5*debit):raise RuntimeError('BUTTERFLY_SENSITIVITY_MISMATCH')
            elif ev is not None:raise RuntimeError('INCOMPLETE_OR_NO_ENTRY_MARK_WAS_EVALUATED')
            if od.get('signal_types')!=exp_signals or (ev or {}).get('signal_types',[])!=exp_signals: raise RuntimeError('INDEPENDENT_SIGNAL_MATH_MISMATCH')
            if exp_signals:
                try: eligible=calendar_base.next_session(session,supported)
                except calendar_base.ResearchBlocked: eligible=None
                event={'signal_session':session,'signal_types':exp_signals,'order_eligible_session':eligible,
                    'trigger_values_used_session_T_only':True,'hypothetical_exit_order_emitted':False,
                    'exit_execution_status':'NOT_MODELED_NO_ORDER_OR_FILL' if eligible else 'NO_NEXT_SUPPORTED_SESSION'}
                expected_events.append(event)
            for sig in od['signal_types']:signal_counts[sig]+=1
        if o.get('signals')!=expected_events:raise RuntimeError('SIGNAL_EVENT_IDENTITY_MISMATCH')
        if not expected_sess and (o.get('terminal_disposition')!='RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT' or o.get('observation_availability_date') is not None): raise RuntimeError('ZERO_SESSION_CENSOR_DISPOSITION_LOST')
        if o.get('actual_execution')!='NOT_OBSERVED' or o.get('verified_dollar_outcome') is not None or o.get('modeled_exit_execution')!='NOT_MODELED_NO_ORDER_OR_FILL': raise RuntimeError('EXECUTION_OR_DOLLAR_CLAIM')
        transitions[(o['strategy_family'],old['terminal_disposition'],o['terminal_disposition'])]+=1
        terminal_counts[o['terminal_disposition']]+=1
    if len(daily)!=len(expected_selected_daily): raise RuntimeError('DYNAMIC_DAILY_ROW_COUNT_MISMATCH')
    if result and (result.get('candidate_count')!=99 or result.get('scenario_count')!=495 or result.get('daily_observation_count')!=len(expected_selected_daily) or result.get('candidate_session_observation_count')!=sum(len(ws[k]) for k in candidates_frozen)):
        raise RuntimeError('RESULT_COUNTS_NOT_SOURCE_DERIVED')
    return {'decision':'SIXTEEN_FAMILY_LIFECYCLE_CARDINALITY_VALIDATED','candidate_count':99,'scenario_count':495,
      'candidate_session_observation_count':sum(len(ws[k]) for k in candidates_frozen),'scenario_session_observation_count':len(expected_selected_daily),
      'window_length_distribution':[{'window_session_count':length,'candidate_count':count} for length,count in sorted(collections.Counter(len(ws[k]) for k in candidates_frozen).items())],
      'zero_session_candidate_count':sum(not ws[k] for k in candidates_frozen),'source_duplicate_count':0,'source_missing_or_extra_count':0,
      'output_signal_counts_by_type':dict(sorted(signal_counts.items())),
      'terminal_disposition_counts':dict(sorted(terminal_counts.items())),
      'before_after_transitions':[{'strategy_family':f,'prior_disposition':a,'terminal_disposition':b,'candidate_scenario_count':v} for (f,a,b),v in sorted(transitions.items())],
      'errors':0}

if __name__=='__main__':print(json.dumps(validate(),indent=2,sort_keys=True))
