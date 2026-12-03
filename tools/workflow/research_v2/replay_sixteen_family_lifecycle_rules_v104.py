"""Deterministic, frozen 99-candidate / 495-scenario lifecycle research replay."""
from __future__ import annotations
import argparse, collections, hashlib, json, math, sys
from datetime import date,datetime,time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as calendar_base
from tools.workflow.owner_authorization import sixteen_family_lifecycle_policy_acceptance_v100 as policy_acceptance
from tools.workflow.owner_authorization import sixteen_family_lifecycle_source_qualification_v104 as source_qualification
from signalforge.runtime.historical_replay.six_family_lifecycle_research_policy_v100 import evaluate_eod_signal, LifecyclePolicyInputError

P563=ROOT/'artifacts/current_run/563_reconcile_twelve_date_d1_research_v100'
P564=ROOT/'artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100'
P565=ROOT/'artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100'
P567=ROOT/'artifacts/current_run/567_prepare_sixteen_family_lifecycle_research_acceptance_v100'
P568=ROOT/'artifacts/current_run/568_sixteen_family_lifecycle_rule_replay_v100'
OUT=ROOT/'artifacts/current_run/572_repair_sixteen_family_lifecycle_determinism_v104'
FROZEN=P568/'frozen_candidate_scenarios_v100.jsonl'
FAMILIES={'long_call_butterfly','long_put_butterfly','long_straddle','long_strangle'}
ENTRY_CLASSES={'MODELED_MARKETABLE_AT_D1_SNAPSHOT','MODELED_INSIDE_SPREAD_FILL_ASSUMED'}
NY=ZoneInfo('America/New_York')

def supported_entry_reference(srow):
    value=srow.get('D_package_cashflow_limit_premium_units')
    return (value is not None and float(value)>0 and
            srow.get('classification_with_inside_spread_assumption') in ENTRY_CLASSES)

def entry_reference_disposition(srow):
    value=srow.get('D_package_cashflow_limit_premium_units')
    if srow.get('classification_with_inside_spread_assumption') not in ENTRY_CLASSES:
        return 'NO_HYPOTHETICAL_D1_ENTRY_CLASSIFICATION'
    if value is None: return 'NO_D1_ENTRY_LIMIT_REFERENCE'
    if float(value)<=0: return 'NONPOSITIVE_OPENING_DEBIT_REFERENCE'
    return 'HYPOTHETICAL_D1_SCENARIO_REFERENCE_NOT_FILL'

def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def _validate_json_tree(value,path='$'):
    if value is None or isinstance(value,(str,bool,int)): return
    if isinstance(value,float):
        if not math.isfinite(value): raise ValueError('NONFINITE_CANONICAL_NUMBER:'+path)
        return
    if isinstance(value,list):
        for i,item in enumerate(value): _validate_json_tree(item,f'{path}[{i}]')
        return
    if isinstance(value,dict):
        for key,item in value.items():
            if not isinstance(key,str): raise TypeError('NON_STRING_CANONICAL_KEY:'+path+':'+repr(key))
            _validate_json_tree(item,path+'.'+key)
        return
    raise TypeError('NON_JSON_CANONICAL_VALUE:'+path+':'+type(value).__name__)
def canon(x):
    """Strict canonical JSON; non-string mapping keys and non-JSON values fail closed."""
    _validate_json_tree(x)
    return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False)
def digest(x): return hashlib.sha256(canon(x).encode('ascii')).hexdigest()
def ordered_transition_rows(counts):
    """Encode internal (family, old disposition, new disposition) Counter keys losslessly."""
    items=list(counts.items()) if hasattr(counts,'items') else list(counts)
    seen=set(); rows=[]
    for key,count in items:
        if not isinstance(key,tuple) or len(key)!=3 or any(not isinstance(part,str) for part in key):
            raise ValueError('TRANSITION_IDENTITY_INVALID')
        if key in seen: raise ValueError('DUPLICATE_TRANSITION_IDENTITY:'+repr(key))
        seen.add(key)
        if isinstance(count,bool) or not isinstance(count,int) or count<0:
            raise ValueError('TRANSITION_COUNT_INVALID:'+repr(key))
        family,before,after=key
        rows.append({'strategy_family':family,'prior_disposition':before,
                     'terminal_disposition':after,'candidate_scenario_count':count})
    return sorted(rows,key=lambda row:(row['strategy_family'],row['prior_disposition'],row['terminal_disposition']))
def ordered_window_distribution(value):
    """Normalize the known integer-keyed window histogram without stringifying keys."""
    if isinstance(value,dict): items=list(value.items())
    elif isinstance(value,list):
        items=[]
        for row in value:
            if not isinstance(row,dict) or set(row)!={'window_session_count','candidate_count'}:
                raise ValueError('WINDOW_DISTRIBUTION_ROW_INVALID')
            items.append((row['window_session_count'],row['candidate_count']))
    else: raise ValueError('WINDOW_DISTRIBUTION_INVALID')
    seen=set(); rows=[]
    for length,count in items:
        if isinstance(length,bool) or not isinstance(length,int) or length<0: raise ValueError('WINDOW_LENGTH_KEY_INVALID')
        if length in seen: raise ValueError('DUPLICATE_WINDOW_LENGTH_KEY:'+str(length))
        seen.add(length)
        if isinstance(count,bool) or not isinstance(count,int) or count<0: raise ValueError('WINDOW_LENGTH_COUNT_INVALID')
        rows.append({'window_session_count':length,'candidate_count':count})
    return sorted(rows,key=lambda row:row['window_session_count'])
def canonical_replay_result(rows):
    """Comparison form with tuple-key indexes represented as ordered typed rows."""
    if not isinstance(rows,tuple) or len(rows)!=5: raise ValueError('REPLAY_RESULT_SHAPE_INVALID')
    outcomes,daily,inputs,transitions,signals=rows
    if not isinstance(inputs,dict): raise ValueError('SOURCE_BINDINGS_INVALID')
    inputs=dict(inputs)
    if 'selected_window_length_distribution' in inputs:
        inputs['selected_window_length_distribution']=ordered_window_distribution(inputs['selected_window_length_distribution'])
    if not isinstance(signals,dict) or any(not isinstance(k,str) for k in signals):
        raise ValueError('SIGNAL_COUNT_KEYS_INVALID')
    return canon({'outcomes':outcomes,'daily_observations':daily,'source_bindings':inputs,
                  'transitions':ordered_transition_rows(transitions),
                  'signal_counts':dict(sorted(signals.items()))})
def readj(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def readjl(p):
    with Path(p).open(encoding='utf-8-sig') as f:return [json.loads(x) for x in f if x.strip()]
def writejl(p,rows):
    Path(p).parent.mkdir(parents=True,exist_ok=True)
    payload=''.join(canon(x)+'\n' for x in rows).encode('ascii')
    p=Path(p)
    if p.exists():
        if p.read_bytes()!=payload: raise RuntimeError('EXISTING_REPLAY_OUTPUT_CONFLICT:'+str(p))
        return
    with p.open('xb') as f:f.write(payload);f.flush()
def writej(p,x):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);payload=(json.dumps(x,sort_keys=True,indent=2,ensure_ascii=True)+'\n').encode('ascii')
    if p.exists():
        if p.read_bytes()!=payload: raise RuntimeError('EXISTING_REPLAY_OUTPUT_CONFLICT:'+str(p))
        return
    with p.open('xb') as f:f.write(payload);f.flush()
def verify_manifest(package):
    mpath=package/'evidence_manifest_v100.json'; m=readj(mpath)
    for rel,entry in m['files'].items():
        p=package/rel
        if not p.is_file() or p.stat().st_size!=entry['bytes'] or sha(p)!=entry['sha256']:
            raise RuntimeError('PREDECESSOR_HASH_MISMATCH:'+package.name+':'+rel)
    return {'path':str(mpath.relative_to(ROOT)),'sha256':sha(mpath),'file_count':len(m['files'])}
def unique_index(rows,key_fn,label):
    result={}
    for row in rows:
        key=key_fn(row)
        if key in result: raise RuntimeError('DUPLICATE_'+label+':'+str(key))
        result[key]=row
    return result
def expected_window_sessions(window):
    sessions=window.get('precommitted_observation_sessions')
    if not isinstance(sessions,list) or any(not isinstance(x,str) for x in sessions): raise RuntimeError('WINDOW_SESSION_LIST_INVALID')
    if len(sessions)!=len(set(sessions)) or sessions!=sorted(sessions): raise RuntimeError('WINDOW_SESSION_ORDER_OR_DUPLICATE')
    if window.get('source_session_count')!=len(sessions) or window.get('window_sessions_observed')!=len(sessions): raise RuntimeError('WINDOW_SESSION_COUNT_INCONSISTENT')
    if not sessions and window.get('window_status')!='RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT': raise RuntimeError('EMPTY_WINDOW_WITHOUT_CENSOR_DISPOSITION')
    if sessions and sessions[0]<=window['D_plus_1_session']: raise RuntimeError('WINDOW_CHRONOLOGY_INVALID')
    return sessions
def assert_exact_identities(actual,expected,label):
    actual=list(actual); expected=set(expected)
    if len(actual)!=len(set(actual)): raise RuntimeError('DUPLICATE_'+label+'_IDENTITY')
    got=set(actual);missing=expected-got;extra=got-expected
    if missing or extra: raise RuntimeError(label+'_IDENTITY_SET_MISMATCH:missing='+str(len(missing))+':extra='+str(len(extra)))
def derive_observation_identities(window_rows,scenario_keys):
    windex=unique_index(window_rows,lambda x:x['candidate_key'],'CANDIDATE_WINDOW')
    sessions={k:expected_window_sessions(w) for k,w in windex.items()}
    session_ids={(k,d) for k,dates in sessions.items() for d in dates}
    daily_ids={(k,sc,d) for k,sc in scenario_keys for d in sessions[k]}
    return windex,sessions,session_ids,daily_ids
def leg_input(leg):
    out=dict(leg)
    quantity=leg.get('quantity')
    side=leg.get('side')
    if quantity is None or isinstance(quantity,bool) or not isinstance(quantity,(int,float)) or quantity<=0:
        raise RuntimeError('AUTHORITATIVE_STAGE06_QUANTITY_MISSING_OR_INVALID')
    if side not in ('long','short'):
        raise RuntimeError('AUTHORITATIVE_STAGE06_SIDE_MISSING_OR_INVALID')
    alias=leg.get('quantity_contracts')
    if alias is not None and float(alias)!=float(quantity):
        raise RuntimeError('STAGE06_QUANTITY_ALIAS_CONFLICT')
    action=leg.get('action')
    if action is not None and str(action).upper() not in ({'BUY'} if side=='long' else {'SELL'}):
        raise RuntimeError('STAGE06_ACTION_SIDE_CONFLICT')
    out['quantity']=quantity
    out['side']=side
    return out
def verify_asof_source_legs(legs,session,expected_ids,code):
    ids=[x.get('contract_identifier') for x in legs]
    if len(ids)!=len(expected_ids) or len(set(ids))!=len(ids) or set(ids)!=set(expected_ids): raise RuntimeError(code+'_EXACT_CONTRACT_MISMATCH')
    cutoff=datetime.combine(date.fromisoformat(session),time(15,45),tzinfo=NY)
    for x in legs:
        source=x.get('source_chain_record',{})
        if source and source.get('contract_id')!=x.get('contract_identifier'): raise RuntimeError(code+'_SOURCE_CONTRACT_MISMATCH')
        if source and any(source.get(k)!=session for k in ('decision_date','observation_date','quote_date')): raise RuntimeError(code+'_SOURCE_SESSION_MISMATCH')
        try: ts=datetime.fromisoformat(x['quote_timestamp'])
        except Exception as exc: raise RuntimeError(code+'_QUOTE_TIMESTAMP_INVALID') from exc
        if ts.tzinfo is None or ts.astimezone(NY).date().isoformat()!=session or ts.astimezone(NY)>cutoff: raise RuntimeError(code+'_QUOTE_OUTSIDE_ASOF_SESSION')
        integrity=x.get('source_partition_integrity') or {}
        if not x.get('source_row_sha256') or not integrity.get('sha256') or integrity.get('status') not in ('PHYSICAL_PARTITION_HASH_VERIFIED','RESTORED_PARENT_D_SOURCE_PHYSICAL_HASH_VERIFIED'):
            raise RuntimeError(code+'_SOURCE_PROVENANCE_INVALID')
        if x.get('status')=='INVALID_BID_ASK_OR_MIDPOINT':
            bid=float(x['bid']);ask=float(x['ask']);mid=float(x['midpoint'])
            if bid>=0 and ask>=bid and mid>=0 and abs(mid-(bid+ask)/2)<=1e-8:
                raise RuntimeError(code+'_INVALID_STATUS_WITH_VALID_MARKET')
            continue
        if x.get('status')!='AVAILABLE': raise RuntimeError(code+'_UNSUPPORTED_QUOTE_DISPOSITION:'+str(x.get('status')))
        bid=float(x['bid']);ask=float(x['ask']);mid=float(x['midpoint'])
        if min(bid,ask,mid)<0 or ask<bid or abs(mid-(bid+ask)/2)>1e-8: raise RuntimeError(code+'_INVALID_QUOTE_VALUES')

def validate_d1_quote_evidence(legs,session,expected_expirations):
    """Validate present D+1 quotes strictly; retain source-declared missing legs."""
    expected_ids=set(expected_expirations)
    ids=[x.get('contract_identifier') for x in legs]
    if len(ids)!=len(expected_ids) or len(set(ids))!=len(ids) or set(ids)!=expected_ids:
        raise RuntimeError('DATE_D1_CONTRACT_IDENTITY_INVALID')
    dispositions=[]
    cutoff=datetime.combine(date.fromisoformat(session),time(15,45),tzinfo=NY)
    for leg in legs:
        status=leg.get('status')
        contract=leg['contract_identifier']
        if status=='MISSING_EXACT_CONTRACT':
            if any(leg.get(name) is not None for name in ('quote_timestamp','observation_session','source_row_sha256','source_chain_record','bid','ask','midpoint')):
                raise RuntimeError('DATE_D1_MISSING_STATUS_CONTRADICTS_QUOTE_EVIDENCE')
            # This carries no quote timestamp. It is an availability/lifecycle
            # disposition, never a timestamp that can pass chronology checks.
            expired=date.fromisoformat(expected_expirations[contract])<date.fromisoformat(session)
            dispositions.append({'contract_identifier':contract,
                'source_observation_status':status,
                'status':'EXPIRED_BEFORE_D1' if expired else 'MISSING_EXACT_CONTRACT',
                'source_partition_status':leg.get('source_partition_integrity',{}).get('status')})
            continue
        if status!='AVAILABLE':
            raise RuntimeError('DATE_D1_QUOTE_INVALID_STATUS:'+str(status))
        source=leg.get('source_chain_record') or {}
        if not source or source.get('contract_id')!=contract:
            raise RuntimeError('DATE_D1_SOURCE_CONTRACT_MISMATCH')
        dates=[source.get('decision_date'),source.get('observation_date'),source.get('quote_date')]
        if any(value!=session for value in dates) or (leg.get('observation_session') is not None and leg.get('observation_session')!=session):
            raise RuntimeError('DATE_D1_QUOTE_WRONG_SESSION')
        integrity=leg.get('source_partition_integrity',{})
        if (not leg.get('source_row_sha256') or not integrity.get('sha256') or
            integrity.get('status')!='PHYSICAL_PARTITION_HASH_VERIFIED' or
            source.get('quote_timestamp')!=leg.get('quote_timestamp') or
            float(source.get('bid'))!=float(leg.get('bid')) or
            float(source.get('ask'))!=float(leg.get('ask')) or
            float(source.get('mid_price'))!=float(leg.get('midpoint'))):
            raise RuntimeError('DATE_D1_SOURCE_ROW_BINDING_INVALID')
        try: ts=datetime.fromisoformat(leg['quote_timestamp'])
        except Exception as exc: raise RuntimeError('DATE_D1_QUOTE_TIMESTAMP_INVALID') from exc
        if ts.tzinfo is None or ts.astimezone(NY).date().isoformat()!=session or ts.astimezone(NY)>cutoff:
            raise RuntimeError('DATE_D1_QUOTE_CHRONOLOGY_INVALID')
        bid=float(leg['bid']);ask=float(leg['ask']);mid=float(leg['midpoint'])
        if min(bid,ask,mid)<0 or ask<bid or abs(mid-(bid+ask)/2)>1e-8:
            raise RuntimeError('DATE_D1_QUOTE_PRICE_INVALID')
        dispositions.append({'contract_identifier':contract,'status':'AVAILABLE',
            'quote_timestamp':leg['quote_timestamp'],'source_row_sha256':leg.get('source_row_sha256'),
            'source_partition_sha256':leg.get('source_partition_integrity',{}).get('sha256')})
    statuses=[x['status'] for x in dispositions]
    if all(x=='AVAILABLE' for x in statuses): aggregate='ALL_LEGS_AVAILABLE'
    elif any(x=='EXPIRED_BEFORE_D1' for x in statuses): aggregate='EXPIRED_OR_LIFECYCLE_BLOCKED'
    elif any(x=='AVAILABLE' for x in statuses): aggregate='PARTIAL_D1_QUOTES'
    else: aggregate='D1_QUOTES_UNAVAILABLE'
    return {'aggregate_status':aggregate,'leg_dispositions':dispositions}
def build_rows():
    # The policy record is checked independently on every invocation; source approval
    # is a separate gate enforced by main before output publication.
    policy=policy_acceptance.verify()
    if policy.get('decision')!='APPROVE': raise RuntimeError('POLICY_ACCEPTANCE_NOT_APPROVED')
    bind563=verify_manifest(P563); bind564=verify_manifest(P564); bind565=verify_manifest(P565)
    lifecycles=readjl(P565/'lifecycle_outcomes_v100.jsonl')
    candidate_rows=[]; scenario_rows=[]
    for dp in sorted((P563/'date_partitions_v100').iterdir()):
        candidate_rows.extend(readjl(dp/'candidate_evidence.jsonl'))
        scenario_rows.extend(readjl(dp/'scenario_results.jsonl'))
    candidates=unique_index(candidate_rows,lambda x:x['candidate_identity']['candidate_key'],'PACKAGE563_CANDIDATE')
    scenarios=unique_index(scenario_rows,lambda x:(x['candidate_key'],x['scenario']),'PACKAGE563_SCENARIO')
    if len(candidates)!=395 or len(scenarios)!=1975: raise RuntimeError('PACKAGE563_BASELINE_IDENTITY_CARDINALITY_MISMATCH')
    lifecycle_index=unique_index(lifecycles,lambda x:(x['candidate_key'],x['scenario']),'PACKAGE565_LIFECYCLE')
    base_rows=[r for r in lifecycles if r.get('strategy_family') in FAMILIES and r.get('terminal_disposition')=='UNSUPPORTED_MANAGEMENT_POLICY']
    keys={(r['candidate_key'],r['scenario']) for r in base_rows}
    candkeys={k for k,s in keys}
    if len(candkeys)!=99 or len(keys)!=495 or len(base_rows)!=495: raise RuntimeError('FROZEN_99_495_IDENTITY_MISMATCH')
    frozen={(x['candidate_key'],x['scenario']) for x in readjl(FROZEN)}
    if frozen!=keys: raise RuntimeError('FROZEN_COHORT_BINDING_MISMATCH')
    if not candkeys.issubset(candidates): raise RuntimeError('PARENT_CANDIDATE_EVIDENCE_MISSING')
    if not keys.issubset(scenarios): raise RuntimeError('D1_SCENARIO_EVIDENCE_MISSING')
    window_rows=readjl(P564/'candidate_window_cohort_v100.jsonl')
    window_index=unique_index(window_rows,lambda x:x['candidate_key'],'CANDIDATE_WINDOW')
    if len(window_index)!=395 or not candkeys.issubset(window_index): raise RuntimeError('CANDIDATE_WINDOW_COVERAGE_MISMATCH')
    window_index,window_sessions,expected_all_sessions,_=derive_observation_identities(window_rows,set(scenarios))
    for key,w in window_index.items():
        ident=candidates[key]['candidate_identity']
        if w.get('decision_date')!=ident.get('decision_date') or w.get('D_plus_1_session')!=ident.get('D_plus_1_session') or w.get('strategy_family')!=ident.get('strategy_family'):
            raise RuntimeError('CANDIDATE_WINDOW_PARENT_BINDING_MISMATCH')
    # Validate the complete predecessor identity relations before selecting the cohort.
    candidate_session_rows=readjl(P565/'candidate_session_observations_v100.jsonl')
    session_index=unique_index(candidate_session_rows,lambda x:(x['candidate_key'],x['observation_session']),'CANDIDATE_SESSION')
    assert_exact_identities(session_index,expected_all_sessions,'PACKAGE565_CANDIDATE_SESSION')
    daily_rows=readjl(P565/'daily_scenario_observations_v100.jsonl')
    daily_index=unique_index(daily_rows,lambda x:(x['candidate_key'],x['scenario'],x['observation_session']),'SCENARIO_SESSION')
    d1keys=set(scenarios)
    if d1keys!={(r['candidate_key'],r['scenario']) for r in lifecycles}: raise RuntimeError('PACKAGE565_SCENARIO_REFERENCE_MISMATCH')
    _,_,_,expected_all_daily=derive_observation_identities(window_rows,d1keys)
    assert_exact_identities(daily_index,expected_all_daily,'PACKAGE565_SCENARIO_SESSION')
    if set(lifecycle_index)!=d1keys: raise RuntimeError('PACKAGE565_LIFECYCLE_IDENTITY_MISMATCH')
    for row in lifecycles:
        if [x['observation_session'] for x in row.get('daily_observation_history',[])]!=window_sessions[row['candidate_key']]:
            raise RuntimeError('PACKAGE565_LIFECYCLE_WINDOW_REFERENCE_MISMATCH')
    sessions={k+'|'+s:session_index[(k,s)] for k in candkeys for s in window_sessions[k]}
    daily={(k,sc,s):daily_index[(k,sc,s)] for k,sc in keys for s in window_sessions[k]}
    expected_selected_sessions=sum(len(window_sessions[k]) for k in candkeys)
    expected_selected_daily=sum(len(window_sessions[k]) for k,sc in keys)
    assert_exact_identities([(x['candidate_key'],x['observation_session']) for x in sessions.values()],{(k,s) for k in candkeys for s in window_sessions[k]},'SELECTED_CANDIDATE_SESSION')
    assert_exact_identities(daily,{(k,sc,s) for k,sc in keys for s in window_sessions[k]},'SELECTED_SCENARIO_SESSION')
    supported=calendar_base.supported_sessions()
    calendar_digest=hashlib.sha256((json.dumps(supported,separators=(',',':'))+'\n').encode()).hexdigest()
    accepted_calendar=readj(P565/'source_bindings_v100.json')
    if len(supported)!=accepted_calendar.get('supported_calendar_session_count') or calendar_digest!=accepted_calendar.get('supported_calendar_digest_sha256'):
        raise RuntimeError('SUPPORTED_CALENDAR_BINDING_MISMATCH')
    outcomes=[]; daily_out=[]; counts=collections.Counter(); signals=collections.Counter()
    for old in sorted(base_rows,key=lambda r:(r['candidate_key'],r['scenario'])):
        key,sc=old['candidate_key'],old['scenario']; c=candidates[key]; identity=c['candidate_identity']; family=identity['strategy_family']; parent=c['parent_candidate']
        if identity.get('decision_date')!=old.get('decision_date') or identity.get('strategy_family')!=family: raise RuntimeError('CANDIDATE_IDENTITY_DRIFT')
        # Recheck retained D and D+1 exact-date observations; they define the scenario
        # reference but never supply a later-session signal.
        d1session=identity.get('D_plus_1_session')
        dquotes=c.get('D_quote_legs',[]); d1quotes=c.get('D1_quote_legs',[])
        expected_d1=calendar_base.next_session(identity['decision_date'],supported)
        if not d1session or d1session!=expected_d1:
            raise RuntimeError('MAPPED_D1_SESSION_MISMATCH')
        if not dquotes: raise RuntimeError('DATE_D_QUOTE_UNAVAILABLE')
        expected_ids=[x['contract_id'] for x in parent.get('legs',[])]
        verify_asof_source_legs(dquotes,identity['decision_date'],expected_ids,'DATE_D')
        d1quote_evidence=validate_d1_quote_evidence(d1quotes,d1session,
            {x['contract_id']:x['expiration'] for x in parent.get('legs',[])})
        srow=scenarios[(key,sc)]; entry=srow.get('D_package_cashflow_limit_premium_units')
        entry_ok=supported_entry_reference(srow)
        entry_disposition=entry_reference_disposition(srow)
        tracks=[]; events=[]; scenario_daily=[]; reasons=[]
        for sess in window_sessions[key]:
            obs=sessions[key+'|'+sess]; day=daily.get((key,sc,sess))
            if day is None: raise RuntimeError('SCENARIO_SESSION_OBSERVATION_MISSING')
            if not (identity['decision_date']<d1session<sess): raise RuntimeError('D_D1_DPLUS2_CHRONOLOGY_INVALID')
            mark_status=obs.get('candidate_mark_status'); row_signals=[]; eval_output=None
            if entry_ok and mark_status=='COMPLETE_PACKAGE_MARK':
                legs=[leg_input(x) for x in parent.get('legs',[])]; quotes=obs.get('leg_observations',[])
                try: next_sess=calendar_base.next_session(sess,supported)
                except calendar_base.ResearchBlocked: next_sess=None
                eval_output=evaluate_eod_signal(family=family,candidate_key=key,scenario=sc,mark_session=sess,
                    next_supported_session=next_sess,supported_sessions=supported,opening_debit=abs(float(entry)),
                    quote_side_package_mark=obs.get('signed_quote_side_mark_premium_units'),mark_status='COMPLETE_PACKAGE_MARK',
                    expected_legs=legs,observed_legs=quotes,sensitivity=family.endswith('butterfly'))
                row_signals=eval_output['signal_types']; events.extend([{'signal_session':sess,'signal_types':row_signals,
                    'order_eligible_session':next_sess,'trigger_values_used_session_T_only':True,
                    'hypothetical_exit_order_emitted':False,'exit_execution_status':'NOT_MODELED_NO_ORDER_OR_FILL' if next_sess else 'NO_NEXT_SUPPORTED_SESSION'}] if row_signals else [])
            else:
                reasons.append(mark_status if mark_status!='COMPLETE_PACKAGE_MARK' else 'NO_HYPOTHETICAL_D1_ENTRY_CLASSIFICATION')
            record={'candidate_key':key,'strategy_family':family,'scenario':sc,'observation_session':sess,
              'candidate_session_observation_key':key+'|'+sess,'source_daily_observation_digest':digest(day),
              'source_candidate_session_digest':digest(obs),'mark_status':mark_status,
              'quote_side_package_mark_premium_units':obs.get('signed_quote_side_mark_premium_units'),
              'midpoint_package_mark_premium_units':obs.get('signed_midpoint_mark_premium_units'),
              'source_checkpoint_physical_sha256s':obs.get('source_checkpoint_physical_sha256s',[]),
              'leg_observations':obs.get('leg_observations',[]),'signal_types':row_signals,
              'signal_evaluation':eval_output,'nonavailability_reason':None if eval_output else (mark_status if mark_status!='COMPLETE_PACKAGE_MARK' else entry_disposition),
              'availability_date':obs.get('availability_date')}
            scenario_daily.append(record); tracks.append(record)
        if not tracks and window_index[key].get('window_status')=='RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT': terminal='RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT'
        elif not entry_ok: terminal='NO_HYPOTHETICAL_ENTRY_REFERENCE'
        elif events: terminal='SIGNAL_OBSERVED_EXIT_NOT_EXECUTED'
        else:
            statuses={x['mark_status'] for x in tracks}
            if 'ALL_LEGS_EXPIRED_NO_SETTLEMENT' in statuses: terminal='EXPIRATION_NO_SETTLEMENT_UNRESOLVED'
            elif 'INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT' in statuses: terminal='PARTIAL_EXPIRATION_UNRESOLVED'
            elif 'NO_VALID_LEG_QUOTES' in statuses: terminal='MISSING_OR_INVALID_OBSERVATION'
            elif old.get('candidate_window_status','').startswith('RIGHT_CENSORED'): terminal='RIGHT_CENSORED'
            elif any(x!='COMPLETE_PACKAGE_MARK' for x in statuses): terminal='INCOMPLETE_RESEARCH_TRAJECTORY'
            else: terminal='RIGHT_CENSORED_AT_FIXED_OBSERVATION_CAP'
        def leg_provenance(x):
            source=x.get('source_chain_record',{})
            return {'contract_identifier':x.get('contract_identifier'),'quote_timestamp':x.get('quote_timestamp'),
                    'bid':x.get('bid'),'ask':x.get('ask'),'midpoint':x.get('midpoint'),'quote_age_seconds':x.get('quote_age_seconds'),
                    'source_streams':source.get('source_streams',{}),'source_row_sha256':x.get('source_row_sha256'),
                    'source_checkpoint_physical_sha256':x.get('source_checkpoint_physical_sha256')}
        dprov={'date_D_candidate_evidence_digest':digest(c),'date_D_quote_leg_provenance':[leg_provenance(x) for x in dquotes],
               'date_D1_quote_leg_provenance':[leg_provenance(x) for x in d1quotes],
               'date_D1_scenario_source_digest':digest(srow),'date_D1_session':d1session,
               'date_D1_quote_aggregate_status':d1quote_evidence['aggregate_status'],
               'date_D1_quote_leg_dispositions':d1quote_evidence['leg_dispositions'],
               'parent_decoded_row_sha256':c.get('parent_decoded_row_sha256')}
        result={'lifecycle_record_id':hashlib.sha256((key+'|'+sc+'|D1_SIX_FAMILY_POLICY_V1').encode()).hexdigest(),
          'candidate_key':key,'strategy_family':family,'decision_date':identity['decision_date'],'D_plus_1_session':d1session,
          'scenario':sc,'prior_terminal_disposition':old['terminal_disposition'],'terminal_disposition':terminal,
          'entry_scenario_classification':srow.get('classification_with_inside_spread_assumption'),
          'modeled_entry_reference_premium_units':float(entry) if entry_ok else None,
          'entry_reference_status':entry_disposition,
          'entry_reference_is_actual_fill':False,'policy_id':'D1_SIXTEEN_FAMILY_LIFECYCLE_RULE_COVERAGE_V1',
          'policy_version':'1.0.0','experimental_policy':True,'signals':events,'session_count':len(tracks),
          'daily_observation_history':[{'observation_session':x['observation_session'],'observation_key':key+'|'+sc+'|'+x['observation_session'],'availability_date':x['availability_date']} for x in tracks],
          'source_provenance':dprov,'modeled_exit_execution':'NOT_MODELED_NO_ORDER_OR_FILL','actual_execution':'NOT_OBSERVED',
          'verified_dollar_outcome':None,'valuation_unit':'PREMIUM_POINTS_X_CONTRACTS',
          'expiration_settlement_disposition':'UNRESOLVED_NO_BOUND_OFFICIAL_SETTLEMENT_OR_EXERCISE_ASSIGNMENT_EVIDENCE',
          'contract_authority_status':old.get('contract_authority_status'),'candidate_window_status':window_index[key].get('window_status'),
          'date_D1_quote_aggregate_status':d1quote_evidence['aggregate_status'],
          'date_D1_quote_leg_dispositions':d1quote_evidence['leg_dispositions'],
          'observation_availability_date':max((x['availability_date'] for x in tracks if x.get('availability_date')),default=None),
          'outcome_availability_basis':'completed exact-session checkpoint date; no arrival timestamp asserted' if tracks else 'RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT'}
        outcomes.append(result); daily_out.extend(scenario_daily); counts[(family,old['terminal_disposition'],terminal)]+=1
        signals.update(t for e in events for t in e['signal_types'])
    inputs={'package563_manifest':bind563,'package564_manifest':bind564,'package565_manifest':bind565,
       'package564_candidate_window_sha256':sha(P564/'candidate_window_cohort_v100.jsonl'),
       'selected_candidate_session_count':expected_selected_sessions,'selected_scenario_session_count':expected_selected_daily,
       'selected_window_length_distribution':[{'window_session_count':length,'candidate_count':count} for length,count in sorted(collections.Counter(len(window_sessions[k]) for k in candkeys).items())],
       'package563_candidate_evidence_files':{str(p.relative_to(ROOT)):sha(p) for p in sorted((P563/'date_partitions_v100').glob('*/candidate_evidence.jsonl'))},
       'package563_scenario_files':{str(p.relative_to(ROOT)):sha(p) for p in sorted((P563/'date_partitions_v100').glob('*/scenario_results.jsonl'))},
       'package565_lifecycle_sha256':sha(P565/'lifecycle_outcomes_v100.jsonl'),
       'package565_daily_sha256':sha(P565/'daily_scenario_observations_v100.jsonl'),
       'package565_candidate_session_sha256':sha(P565/'candidate_session_observations_v100.jsonl'),
       'policy_decision_id':policy['decision_id'],'policy_decision_record_sha256':policy['record_sha256'],
       'policy_spec_sha256':sha(P567/'sixteen_family_lifecycle_rule_coverage_policy_v100.json'),
       'policy_module_sha256':sha(ROOT/'src/signalforge/runtime/historical_replay/six_family_lifecycle_research_policy_v100.py'),
       'supported_calendar_count':len(supported),'supported_calendar_sha256':calendar_digest}
    return outcomes,daily_out,inputs,counts,signals

def main():
    argparse.ArgumentParser().parse_args()
    try: source=source_qualification.verify()
    except (source_qualification.Blocked,OSError) as exc:
        raise SystemExit('SOURCE_QUALIFICATION_APPROVE_REQUIRED_BEFORE_REAL_99_CANDIDATE_REPLAY:'+str(exc)) from exc
    if source.get('decision')!='APPROVE': raise SystemExit('SOURCE_QUALIFICATION_APPROVE_REQUIRED_BEFORE_REAL_99_CANDIDATE_REPLAY')
    from tools.workflow.research_v2 import preflight_sixteen_family_lifecycle_inputs_v104 as independent_preflight
    preflight1=independent_preflight.validate();preflight2=independent_preflight.validate()
    if canon(preflight1)!=canon(preflight2): raise SystemExit('NONDETERMINISTIC_INPUT_PREFLIGHT')
    if preflight1.get('decision')!='INPUT_PREFLIGHT_PASS': raise SystemExit('FULL_COHORT_INPUT_PREFLIGHT_FAILED:'+json.dumps(preflight1.get('mismatch_counts',{}),sort_keys=True))
    rows1=build_rows(); rows2=build_rows()
    if canonical_replay_result(rows1)!=canonical_replay_result(rows2): raise SystemExit('NONDETERMINISTIC_REPLAY')
    OUT.mkdir(parents=True,exist_ok=True)
    outcomes,dailies,inputs,counts,signals=rows1
    preflight_bytes=(json.dumps(preflight1,sort_keys=True,indent=2,ensure_ascii=True)+'\n').encode('ascii')
    preflight_path=OUT/'whole_cohort_preflight_v104.json'
    if preflight_path.exists() and preflight_path.read_bytes()!=preflight_bytes: raise SystemExit('EXISTING_PREFLIGHT_OUTPUT_CONFLICT')
    if not preflight_path.exists(): preflight_path.write_bytes(preflight_bytes)
    inputs['whole_cohort_preflight_path']=str(preflight_path.relative_to(ROOT))
    inputs['whole_cohort_preflight_sha256']=sha(preflight_path)
    writejl(OUT/'lifecycle_outcomes_v104.jsonl',outcomes); writejl(OUT/'daily_observations_v104.jsonl',dailies)
    from tools.workflow.research_v2 import validate_sixteen_family_lifecycle_rules_v104 as independent
    validation=independent.validate({'outcomes':outcomes,'daily_observations':dailies,'source_bindings':inputs})
    if validation.get('decision')!='SIXTEEN_FAMILY_LIFECYCLE_CARDINALITY_VALIDATED' or validation.get('errors')!=0:
        raise SystemExit('INDEPENDENT_REPLAY_VALIDATION_FAILED')
    if validation.get('before_after_transitions')!=ordered_transition_rows(counts):
        raise SystemExit('INDEPENDENT_TRANSITION_COUNT_MISMATCH')
    if validation.get('output_signal_counts_by_type')!=dict(sorted(signals.items())):
        raise SystemExit('INDEPENDENT_SIGNAL_COUNT_MISMATCH')
    terminal_counts=dict(sorted(collections.Counter(x['terminal_disposition'] for x in outcomes).items()))
    if validation.get('terminal_disposition_counts')!=terminal_counts:
        raise SystemExit('INDEPENDENT_TERMINAL_DISPOSITION_COUNT_MISMATCH')
    result={'artifact_type':'sixteen_family_lifecycle_rule_replay_result_v104','decision':'SIXTEEN_FAMILY_LIFECYCLE_RULE_REPLAY_COMPLETE','is_ready':True,
      'candidate_count':len({x['candidate_key'] for x in outcomes}),'scenario_count':len(outcomes),'candidate_session_observation_count':inputs['selected_candidate_session_count'],'daily_observation_count':len(dailies),
      'family_counts':dict(sorted(collections.Counter(x['strategy_family'] for x in outcomes).items())),
      'terminal_disposition_counts':dict(sorted(collections.Counter(x['terminal_disposition'] for x in outcomes).items())),
      'before_after_transitions':ordered_transition_rows(counts),'signal_type_counts':dict(sorted(signals.items())),
      'actual_execution_records':0,'verified_dollar_outcomes':0,'full_universe_materialized':False,'parent_universe_structures':119832184,
      'source_bindings':inputs,'deterministic_byte_identical_double_replay':True,'independent_validation':validation}
    writej(OUT/'result_v104.json',result)
    writej(OUT/'independent_validation_v104.json',validation)
    print(json.dumps(result,indent=2,sort_keys=True))
if __name__=='__main__': main()
