"""Deterministic, frozen 99-candidate / 495-scenario lifecycle research replay."""
from __future__ import annotations
import argparse, collections, hashlib, json, sys
from datetime import date,datetime,time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as calendar_base
from tools.workflow.owner_authorization import sixteen_family_lifecycle_policy_acceptance_v100 as policy_acceptance
from tools.workflow.owner_authorization import sixteen_family_lifecycle_source_qualification_v100 as source_qualification
from signalforge.runtime.historical_replay.six_family_lifecycle_research_policy_v100 import evaluate_eod_signal, LifecyclePolicyInputError

P563=ROOT/'artifacts/current_run/563_reconcile_twelve_date_d1_research_v100'
P565=ROOT/'artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100'
P567=ROOT/'artifacts/current_run/567_prepare_sixteen_family_lifecycle_research_acceptance_v100'
OUT=ROOT/'artifacts/current_run/568_sixteen_family_lifecycle_rule_replay_v100'
FAMILIES={'long_call_butterfly','long_put_butterfly','long_straddle','long_strangle'}
ENTRY_CLASSES={'MODELED_MARKETABLE_AT_D1_SNAPSHOT','MODELED_INSIDE_SPREAD_FILL_ASSUMED'}
NY=ZoneInfo('America/New_York')

def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def canon(x): return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True)
def digest(x): return hashlib.sha256(canon(x).encode('ascii')).hexdigest()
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
def leg_input(leg):
    out=dict(leg)
    out['side']='long' if str(leg.get('action','')).upper()=='BUY' else 'short'
    out['quantity']=leg.get('quantity_contracts')
    return out
def verify_asof_source_legs(legs,session,expected_ids,code):
    ids=[x.get('contract_identifier') for x in legs]
    if len(ids)!=len(expected_ids) or len(set(ids))!=len(ids) or set(ids)!=set(expected_ids): raise RuntimeError(code+'_EXACT_CONTRACT_MISMATCH')
    cutoff=datetime.combine(date.fromisoformat(session),time(15,45),tzinfo=NY)
    for x in legs:
        source=x.get('source_chain_record',{})
        if source and source.get('contract_id')!=x.get('contract_identifier'): raise RuntimeError(code+'_SOURCE_CONTRACT_MISMATCH')
        try: ts=datetime.fromisoformat(x['quote_timestamp'])
        except Exception as exc: raise RuntimeError(code+'_QUOTE_TIMESTAMP_INVALID') from exc
        if ts.tzinfo is None or ts.astimezone(NY).date().isoformat()!=session or ts.astimezone(NY)>cutoff: raise RuntimeError(code+'_QUOTE_OUTSIDE_ASOF_SESSION')
        bid=float(x['bid']);ask=float(x['ask']);mid=float(x['midpoint'])
        if min(bid,ask,mid)<0 or ask<bid or abs(mid-(bid+ask)/2)>1e-8: raise RuntimeError(code+'_INVALID_QUOTE_VALUES')
def build_rows():
    # The policy record is checked independently on every invocation; source approval
    # is a separate gate enforced by main before output publication.
    policy=policy_acceptance.verify()
    if policy.get('decision')!='APPROVE': raise RuntimeError('POLICY_ACCEPTANCE_NOT_APPROVED')
    bind563=verify_manifest(P563); bind565=verify_manifest(P565)
    lifecycles=readjl(P565/'lifecycle_outcomes_v100.jsonl')
    candidates={}; scenarios={}
    for dp in sorted((P563/'date_partitions_v100').iterdir()):
        for c in readjl(dp/'candidate_evidence.jsonl'):
            key=c['candidate_identity']['candidate_key']; candidates[key]=c
        for s in readjl(dp/'scenario_results.jsonl'):
            scenarios[(s['candidate_key'],s['scenario'])]=s
    base_rows=[r for r in lifecycles if r.get('strategy_family') in FAMILIES and r.get('terminal_disposition')=='UNSUPPORTED_MANAGEMENT_POLICY']
    keys={(r['candidate_key'],r['scenario']) for r in base_rows}
    candkeys={k for k,s in keys}
    if len(candkeys)!=99 or len(keys)!=495 or len(base_rows)!=495: raise RuntimeError('FROZEN_99_495_IDENTITY_MISMATCH')
    frozen={(x['candidate_key'],x['scenario']) for x in readjl(OUT/'frozen_candidate_scenarios_v100.jsonl')}
    if frozen!=keys: raise RuntimeError('FROZEN_COHORT_BINDING_MISMATCH')
    if not candkeys.issubset(candidates): raise RuntimeError('PARENT_CANDIDATE_EVIDENCE_MISSING')
    if not keys.issubset(scenarios): raise RuntimeError('D1_SCENARIO_EVIDENCE_MISSING')
    sessions={r['candidate_session_observation_key']:r for r in readjl(P565/'candidate_session_observations_v100.jsonl') if r.get('candidate_key') in candkeys}
    daily={(r['candidate_key'],r['scenario'],r['observation_session']):r for r in readjl(P565/'daily_scenario_observations_v100.jsonl') if r.get('candidate_key') in candkeys}
    if len(sessions)!=990 or len(daily)!=4950: raise RuntimeError('FROZEN_DAILY_OBSERVATION_CARDINALITY_MISMATCH')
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
        def quote_session(x): return x.get('observation_session') or x.get('source_chain_record',{}).get('observation_date') or str(x.get('quote_timestamp',''))[:10]
        if not dquotes or any(quote_session(x)!=identity['decision_date'] for x in dquotes): raise RuntimeError('DATE_D_QUOTE_CHRONOLOGY_INVALID')
        if not d1quotes or any(quote_session(x)!=d1session for x in d1quotes) or not d1session or d1session<=identity['decision_date']:
            raise RuntimeError('DATE_D1_QUOTE_CHRONOLOGY_INVALID')
        expected_ids=[x['contract_id'] for x in parent.get('legs',[])]
        verify_asof_source_legs(dquotes,identity['decision_date'],expected_ids,'DATE_D')
        verify_asof_source_legs(d1quotes,d1session,expected_ids,'DATE_D1')
        srow=scenarios[(key,sc)]; entry=srow.get('D_package_cashflow_limit_premium_units')
        entry_ok=entry is not None and srow.get('classification_with_inside_spread_assumption') in ENTRY_CLASSES
        tracks=[]; events=[]; scenario_daily=[]; reasons=[]
        for sess in sorted(x['observation_session'] for x in sessions.values() if x['candidate_key']==key):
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
              'signal_evaluation':eval_output,'nonavailability_reason':None if eval_output else (mark_status if mark_status!='COMPLETE_PACKAGE_MARK' else 'NO_HYPOTHETICAL_D1_ENTRY_CLASSIFICATION'),
              'availability_date':obs.get('availability_date')}
            scenario_daily.append(record); tracks.append(record)
        if not entry_ok: terminal='NO_HYPOTHETICAL_ENTRY_REFERENCE'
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
               'parent_decoded_row_sha256':c.get('parent_decoded_row_sha256')}
        result={'lifecycle_record_id':hashlib.sha256((key+'|'+sc+'|D1_SIX_FAMILY_POLICY_V1').encode()).hexdigest(),
          'candidate_key':key,'strategy_family':family,'decision_date':identity['decision_date'],'D_plus_1_session':d1session,
          'scenario':sc,'prior_terminal_disposition':old['terminal_disposition'],'terminal_disposition':terminal,
          'entry_scenario_classification':srow.get('classification_with_inside_spread_assumption'),
          'modeled_entry_reference_premium_units':abs(float(entry)) if entry_ok else None,
          'entry_reference_is_actual_fill':False,'policy_id':'D1_SIXTEEN_FAMILY_LIFECYCLE_RULE_COVERAGE_V1',
          'policy_version':'1.0.0','experimental_policy':True,'signals':events,'session_count':len(tracks),
          'daily_observation_history':[{'observation_session':x['observation_session'],'observation_key':key+'|'+sc+'|'+x['observation_session'],'availability_date':x['availability_date']} for x in tracks],
          'source_provenance':dprov,'modeled_exit_execution':'NOT_MODELED_NO_ORDER_OR_FILL','actual_execution':'NOT_OBSERVED',
          'verified_dollar_outcome':None,'valuation_unit':'PREMIUM_POINTS_X_CONTRACTS',
          'expiration_settlement_disposition':'UNRESOLVED_NO_BOUND_OFFICIAL_SETTLEMENT_OR_EXERCISE_ASSIGNMENT_EVIDENCE',
          'contract_authority_status':old.get('contract_authority_status'),'candidate_window_status':old.get('candidate_window_status'),
          'observation_availability_date':max((x['availability_date'] for x in tracks if x.get('availability_date')),default=None),
          'outcome_availability_basis':'completed exact-session checkpoint date; no arrival timestamp asserted'}
        outcomes.append(result); daily_out.extend(scenario_daily); counts[(family,old['terminal_disposition'],terminal)]+=1
        signals.update(t for e in events for t in e['signal_types'])
    inputs={'package563_manifest':bind563,'package565_manifest':bind565,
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
    rows1=build_rows(); rows2=build_rows()
    if canon(rows1)!=canon(rows2): raise SystemExit('NONDETERMINISTIC_REPLAY')
    OUT.mkdir(parents=True,exist_ok=True)
    outcomes,dailies,inputs,counts,signals=rows1
    writejl(OUT/'lifecycle_outcomes_v100.jsonl',outcomes); writejl(OUT/'daily_observations_v100.jsonl',dailies)
    result={'artifact_type':'sixteen_family_lifecycle_rule_replay_result_v100','decision':'SIXTEEN_FAMILY_LIFECYCLE_RULE_REPLAY_COMPLETE','is_ready':True,
      'candidate_count':len({x['candidate_key'] for x in outcomes}),'scenario_count':len(outcomes),'daily_observation_count':len(dailies),
      'family_counts':dict(sorted(collections.Counter(x['strategy_family'] for x in outcomes).items())),
      'terminal_disposition_counts':dict(sorted(collections.Counter(x['terminal_disposition'] for x in outcomes).items())),
      'before_after_transitions':{f'{a}->{b}':n for (fam,a,b),n in sorted(counts.items())},'signal_type_counts':dict(sorted(signals.items())),
      'actual_execution_records':0,'verified_dollar_outcomes':0,'full_universe_materialized':False,'parent_universe_structures':119832184,
      'source_bindings':inputs,'deterministic_byte_identical_double_replay':True}
    from tools.workflow.research_v2 import validate_sixteen_family_lifecycle_rules_v100 as independent
    validation=independent.validate(result)
    result['independent_validation']=validation
    writej(OUT/'result_v100.json',result)
    writej(OUT/'independent_validation_v100.json',validation)
    print(json.dumps(result,indent=2,sort_keys=True))
if __name__=='__main__': main()
