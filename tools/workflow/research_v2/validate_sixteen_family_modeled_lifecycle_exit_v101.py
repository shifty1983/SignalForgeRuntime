"""Independent validator for package 573 next-session modeled exit scenarios."""
from __future__ import annotations
import collections, datetime as dt, hashlib, json, math
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path.cwd(); P563=ROOT/'artifacts/current_run/563_reconcile_twelve_date_d1_research_v100'; P564=ROOT/'artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100'; P565=ROOT/'artifacts/current_run/565_bounded_strategy_lifecycle_outcome_foundation_v100'; P568=ROOT/'artifacts/current_run/568_sixteen_family_lifecycle_rule_replay_v100'; P572=ROOT/'artifacts/current_run/572_repair_sixteen_family_lifecycle_determinism_v104'; OUT=ROOT/'artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101'; NY=ZoneInfo('America/New_York')
FOUR={'long_call_butterfly','long_put_butterfly','long_straddle','long_strangle'}
EXIT_LIMITS={'MARKETABLE':0.0,'MIDPOINT':0.5,'INSIDE_25':0.25,'INSIDE_50':0.5,'INSIDE_75':0.75}

def _sha(p):
 h=hashlib.sha256()
 with Path(p).open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def _json(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def _jsonl(p):
 with Path(p).open(encoding='utf-8-sig') as f:return [json.loads(x) for x in f if x.strip()]
def _digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')).hexdigest()
def _unique(rows,key,label):
 out={}
 for r in rows:
  k=key(r)
  if k in out:raise RuntimeError('INDEPENDENT_DUPLICATE_'+label+':'+repr(k))
  out[k]=r
 return out
def _all(folder,name):
 out=[]
 for d in sorted((folder/'date_partitions_v100').iterdir()):
  if d.is_dir():out.extend(_jsonl(d/name))
 return out
def _closing_quote(parent,obs,session):
 legs=parent.get('legs',[]); quotes=obs.get('leg_observations',[])
 exp={x['contract_id']:x for x in legs}; ids=[x.get('contract_identifier') for x in quotes]
 if len(ids)!=len(exp) or len(set(ids))!=len(ids) or set(ids)!=set(exp):raise RuntimeError('INDEPENDENT_EXIT_CONTRACT_SET_MISMATCH')
 cutoff=dt.datetime.combine(dt.date.fromisoformat(session),dt.time(15,45),NY); bid=ask=mid=0.0
 evidence=[]
 for q in quotes:
  leg=exp[q['contract_identifier']]
  if q.get('status')!='AVAILABLE':raise RuntimeError('INDEPENDENT_EXIT_QUOTE_UNAVAILABLE_ON_COMPLETE_MARK')
  if q.get('action')!=('BUY' if leg['side']=='long' else 'SELL') or float(q.get('quantity_contracts'))!=float(leg['quantity']):raise RuntimeError('INDEPENDENT_EXIT_ORIGINAL_SIGNED_LEG_MISMATCH')
  if q.get('expiration') not in (None,leg['expiration']) or not q.get('source_row_sha256') or not q.get('source_checkpoint_physical_sha256'):raise RuntimeError('INDEPENDENT_EXIT_SOURCE_OR_EXPIRY_BINDING_INVALID')
  b,a,m=float(q['bid']),float(q['ask']),float(q['midpoint'])
  if not all(math.isfinite(x) for x in (b,a,m)) or b<0 or a<b or not math.isclose(m,(b+a)/2,abs_tol=1e-8):raise RuntimeError('INDEPENDENT_EXIT_QUOTE_PRICE_INVALID')
  stamp=dt.datetime.fromisoformat(str(q['quote_timestamp']).replace('Z','+00:00'))
  if stamp.tzinfo is None or stamp.astimezone(NY).date().isoformat()!=session or stamp.astimezone(NY)>cutoff:raise RuntimeError('INDEPENDENT_EXIT_QUOTE_CHRONOLOGY_INVALID')
  # Reverse the authoritative signed position for liquidation: long BUY -> SELL; short SELL -> BUY.
  close_action='SELL' if q['action']=='BUY' else 'BUY'; qty=float(q['quantity_contracts'])
  if close_action=='BUY': bid+=qty*b; ask+=qty*a; mid+=qty*m
  else: bid-=qty*a; ask-=qty*b; mid-=qty*m
  evidence.append(q)
 if obs.get('candidate_mark_status')!='COMPLETE_PACKAGE_MARK':raise RuntimeError('INDEPENDENT_T_SIGNAL_OR_EXIT_MARK_INCOMPLETE')
 direction='NET_DEBIT' if mid>1e-12 else 'NET_CREDIT' if mid< -1e-12 else 'ZERO_NET'
 return {'bid':bid,'ask':ask,'midpoint':mid,'spread':ask-bid,'direction':direction},evidence
def _get_events(lifecycle,four):
 events=lifecycle.get('signals',[]) if four else lifecycle.get('signal_events',[])
 rows=[]
 for e in events or []:
  if e.get('signal_types'):
   rows.append({'signal_session':e.get('signal_session'),'eligible_session':e.get('order_eligible_session'),'signal_types':sorted(set(e['signal_types'])),'trigger_values_used_session_T_only':e.get('trigger_values_used_session_T_only') is True})
 return sorted(rows,key=lambda x:(x['signal_session'] or '',x['eligible_session'] or '',x['signal_types']))

def validate(rows=None,result=None):
 from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as calendar
 from tools.workflow.research_v2 import validate_bounded_strategy_lifecycle_outcome_foundation_v100 as v565
 from tools.workflow.research_v2 import validate_sixteen_family_lifecycle_rules_v104 as v572
 from tools.workflow.owner_authorization import sixteen_family_lifecycle_source_qualification_v104 as q104
 source=q104.verify()
 if source.get('decision')!='APPROVE':raise RuntimeError('V104_OWNER_SOURCE_APPROVAL_INVALID')
 v565.verify_manifest(P563);v565.verify_manifest(P564)
 old_records=_jsonl(P565/'lifecycle_outcomes_v100.jsonl');old_daily_source=_jsonl(P565/'daily_scenario_observations_v100.jsonl');old_session_source=_jsonl(P565/'candidate_session_observations_v100.jsonl')
 if v565.check(old_records,old_daily_source,old_session_source) or len(old_records)!=1975 or v572.validate().get('errors')!=0:raise RuntimeError('PREDECESSOR_VALIDATION_FAILED')
 candidates=_all(P563,'candidate_evidence.jsonl');scenarios=_all(P563,'scenario_results.jsonl')
 ci=_unique(candidates,lambda x:x['candidate_identity']['candidate_key'],'CANDIDATE');si=_unique(scenarios,lambda x:(x['candidate_key'],x['scenario']),'ENTRY_SCENARIO')
 oldrows=_jsonl(P565/'lifecycle_outcomes_v100.jsonl'); oi=_unique(oldrows,lambda x:(x['candidate_key'],x['scenario']),'OLD_OUTCOME')
 newrows=_jsonl(P572/'lifecycle_outcomes_v104.jsonl'); ni=_unique(newrows,lambda x:(x['candidate_key'],x['scenario']),'NEW_OUTCOME')
 windows=_unique(_jsonl(P564/'candidate_window_cohort_v100.jsonl'),lambda x:x['candidate_key'],'WINDOW')
 old_session=_unique(_jsonl(P565/'candidate_session_observations_v100.jsonl'),lambda x:(x['candidate_key'],x['observation_session']),'OLD_SESSION')
 old_daily=_unique(_jsonl(P565/'daily_scenario_observations_v100.jsonl'),lambda x:(x['candidate_key'],x['scenario'],x['observation_session']),'OLD_DAILY')
 new_daily=_jsonl(P572/'daily_observations_v104.jsonl'); new_session={}
 for r in new_daily:
  r=dict(r);r['candidate_mark_status']=r.get('mark_status')
  k=(r['candidate_key'],r['observation_session']); prev=new_session.get(k)
  if prev is not None and (prev.get('leg_observations')!=r.get('leg_observations') or prev.get('candidate_mark_status')!=r.get('candidate_mark_status')):raise RuntimeError('INDEPENDENT_SHARED_SESSION_CONFLICT')
  new_session[k]=r
 if len(ci)!=395 or len(si)!=1975 or set(si)!=set(oi) or len(windows)!=395 or len(old_session)!=3790 or len(old_daily)!=18950 or len(new_session)!=950 or len(new_daily)!=4750:raise RuntimeError('INDEPENDENT_SOURCE_CARDINALITY_INVALID')
 four={k for k in si if ci[k[0]]['candidate_identity']['strategy_family'] in FOUR}; twelve=set(si)-four
 if four!=set(ni) or len(four)!=495 or len(twelve)!=1480:raise RuntimeError('INDEPENDENT_12_4_COHORT_RECONCILIATION_INVALID')
 frozen=_unique(_jsonl(P568/'frozen_candidate_scenarios_v100.jsonl'),lambda x:(x['candidate_key'],x['scenario']),'FROZEN_FOUR_FAMILY')
 if set(frozen)!=four:raise RuntimeError('INDEPENDENT_V104_FROZEN_IDENTITY_MISMATCH')
 if rows is None:
  rows=[]
  for p in sorted((OUT/'date_partitions_v101').glob('*/modeled_exit_scenarios.jsonl')):rows.extend(_jsonl(p))
 result=result or _json(OUT/'result_v101.json')
 outi=_unique(rows,lambda x:(x['candidate_key'],x['entry_scenario'],x['exit_scenario']),'EXIT_ROW')
 expected={(key,scenario,exit_s) for key,scenario in si for exit_s in EXIT_LIMITS}
 if len(outi)!=9875 or set(outi)!=expected:raise RuntimeError('INDEPENDENT_EXIT_OUTPUT_IDENTITY_MISMATCH')
 sessions=calendar.supported_sessions(); bindings=result.get('source_bindings',{})
 for rel,h in bindings.items():
  if _sha(ROOT/rel)!=h:raise RuntimeError('INDEPENDENT_SOURCE_HASH_MISMATCH:'+rel)
 sigrow=collections.Counter(); statuses=collections.Counter(); family_status=collections.Counter(); errors=[]; completion=collections.Counter();
 all_session={k:r for k,r in old_session.items() if ci[k[0]]['candidate_identity']['strategy_family'] not in FOUR};all_session.update(new_session)
 for pair in sorted(si):
  key,entry_s=pair;c=ci[key]; family=c['candidate_identity']['strategy_family']; old=oi[pair]; fourfam=family in FOUR; lifecycle=ni[pair] if fourfam else old
  events=_get_events(lifecycle,fourfam); entry=lifecycle.get('modeled_entry_reference_premium_units'); entry_status=lifecycle.get('entry_reference_status')
  if events and (entry is None or entry_status!='HYPOTHETICAL_D1_SCENARIO_REFERENCE_NOT_FILL'):raise RuntimeError('INDEPENDENT_SIGNAL_WITHOUT_ENTRY')
  if events: sigrow[family]+=1
  first=events[0] if events else None; T=T1=None;eligible=None
  if first:
   expected_next=next((s for s in sessions if s>first['signal_session']),None)
   if first['trigger_values_used_session_T_only'] is not True or first['eligible_session']!=expected_next:raise RuntimeError('INDEPENDENT_SIGNAL_NEXT_SESSION_CHRONOLOGY_INVALID')
   if first['signal_session'] not in windows[key].get('precommitted_observation_sessions',[]):raise RuntimeError('INDEPENDENT_SIGNAL_OUTSIDE_WINDOW')
   eligible=expected_next;T=all_session.get((key,first['signal_session']));T1=all_session.get((key,eligible)) if eligible else None
   if T is None:raise RuntimeError('INDEPENDENT_SIGNAL_SESSION_MISSING')
   _closing_quote(c['parent_candidate'],T,first['signal_session'])
   if eligible in windows[key].get('precommitted_observation_sessions',[]) and T1 is None:raise RuntimeError('INDEPENDENT_NEXT_SESSION_MISSING')
   if not fourfam:
    for e in events:
     d=old_daily.get((key,entry_s,e['signal_session']))
     if d is None or not set(e['signal_types']).issubset(set(d.get('trigger_signal_types',[]))):raise RuntimeError('INDEPENDENT_LEGACY_SIGNAL_BINDING_INVALID')
  for exit_s in EXIT_LIMITS:
   out=outi[(key,entry_s,exit_s)]
   expected_source='PACKAGE572_V104' if fourfam else 'PACKAGE565_12_FAMILY_FOUNDATION'
   if (out['strategy_family']!=family or out['candidate_decision_date']!=c['candidate_identity']['decision_date'] or
       out['source_lifecycle_record_id']!=lifecycle.get('lifecycle_record_id') or out['source_lifecycle_input']!=expected_source or
       out['candidate_evidence_digest']!=_digest(c) or out.get('predecessor_foundation_terminal_disposition')!=old.get('terminal_disposition') or
       out.get('management_source_terminal_disposition')!=lifecycle.get('terminal_disposition') or
       out.get('source_expiration_settlement_disposition')!=lifecycle.get('expiration_settlement_disposition') or
       out.get('source_contract_authority_status')!=lifecycle.get('contract_authority_status') or
       out.get('candidate_window_status')!=lifecycle.get('candidate_window_status')):raise RuntimeError('INDEPENDENT_PARENT_IDENTITY_OR_PROVENANCE_MISMATCH')
   if out['entry_reference_is_actual_fill'] is not False or out['actual_execution']!='NOT_OBSERVED' or out.get('actual_realized_pnl') is not None or out.get('verified_dollar_pnl') is not None:raise RuntimeError('INDEPENDENT_ACTUAL_OR_DOLLAR_CLAIM_INVALID')
   if out.get('exit_order_attempt_count')!=(1 if first else 0):raise RuntimeError('INDEPENDENT_REPEATED_OR_MISSING_EXIT_ORDER')
   if out.get('subsequent_signal_count_suppressed')!=max(0,len(events)-1):raise RuntimeError('INDEPENDENT_REATTEMPT_POLICY_VIOLATION')
   if (out.get('management_signal_session')!=(first['signal_session'] if first else None) or
       out.get('exit_order_eligible_session')!=eligible or
       out.get('management_signal_types')!=(first['signal_types'] if first else [])):
    raise RuntimeError('INDEPENDENT_FIRST_SIGNAL_SELECTION_INVALID')
   if out.get('exit_reattempt_policy')!='NONE; unfilled remains open/unresolved':raise RuntimeError('INDEPENDENT_REATTEMPT_POLICY_INVALID')
   expected_status='NO_MANAGEMENT_SIGNAL' if first and entry is not None else 'NO_HYPOTHETICAL_ENTRY_REFERENCE' if not first and entry is None else 'NO_MANAGEMENT_SIGNAL'
   expected_attempt={'status':expected_status}
   if first:
    expiries=[dt.date.fromisoformat(x['expiration']) for x in c['parent_candidate']['legs']]
    if any(x<=dt.date.fromisoformat(eligible) for x in expiries):
     expected_attempt={'status':'EXPIRATION_BOUNDARY_UNRESOLVED'}
    elif T1 is None:
     expected_attempt={'status':'RIGHT_CENSORED_NO_NEXT_SESSION_OBSERVATION'}
    elif T1.get('candidate_mark_status') in {'ALL_LEGS_EXPIRED_NO_SETTLEMENT','INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT'}:
     expected_attempt={'status':'EXPIRATION_BOUNDARY_UNRESOLVED'}
    elif T1.get('candidate_mark_status')!='COMPLETE_PACKAGE_MARK':
     expected_attempt={'status':'OPEN_UNRESOLVED_EXIT_QUOTE_UNAVAILABLE'}
    else:
     qt,_=_closing_quote(c['parent_candidate'],T,first['signal_session']); q1,ev1=_closing_quote(c['parent_candidate'],T1,eligible)
     imp=EXIT_LIMITS[exit_s]; lim=qt['ask']+2*imp*(qt['midpoint']-qt['ask']); cls='MODELED_MARKETABLE_AT_D1_SNAPSHOT' if q1['ask']<=lim+1e-12 else 'MODELED_INSIDE_SPREAD_FILL_ASSUMED' if q1['bid']-1e-12<=lim<=q1['ask']+1e-12 else 'MODELED_NO_FILL'
     st='MODELED_MARKETABLE_AT_T_PLUS_1_ASOF' if cls=='MODELED_MARKETABLE_AT_D1_SNAPSHOT' else 'MODELED_INSIDE_SPREAD_FILL_ASSUMED' if cls=='MODELED_INSIDE_SPREAD_FILL_ASSUMED' else 'OPEN_UNRESOLVED_ONE_SESSION_NO_FILL_NO_REATTEMPT'
     expected_attempt={'status':st,'model_classification':cls,'scenario_limit_cash_outflow_premium_units':lim,'signal_session_close_package_quote_premium_units':qt,'eligible_session_close_package_quote_premium_units':q1,
      'modeled_entry_cash_outflow_premium_units':float(entry),'modeled_net_pnl_premium_units':-(float(entry)+lim) if cls!='MODELED_NO_FILL' else None,
      'signal_quote_source_row_hashes':sorted(q['source_row_sha256'] for q in _closing_quote(c['parent_candidate'],T,first['signal_session'])[1]),
      'eligible_quote_source_row_hashes':sorted(q['source_row_sha256'] for q in ev1),
      'signal_quote_evidence_digest':_digest(_closing_quote(c['parent_candidate'],T,first['signal_session'])[1]),
      'eligible_quote_evidence_digest':_digest(ev1)}
   if out.get('status')!=expected_attempt['status'] or out.get('lifecycle_outcome_status')!=('COMPLETED_HYPOTHETICAL_MODELED_EXIT' if expected_attempt.get('modeled_net_pnl_premium_units') is not None else expected_attempt['status']):raise RuntimeError('INDEPENDENT_EXIT_DISPOSITION_MISMATCH:'+repr((pair,exit_s)))
   for field,value in expected_attempt.items():
    if field in {'status'}:continue
    observed=out.get(field)
    if isinstance(value,float):
     if observed is None or not math.isclose(float(observed),value,rel_tol=0,abs_tol=1e-8):raise RuntimeError('INDEPENDENT_EXIT_NUMERIC_MISMATCH:'+field)
    elif isinstance(value,dict):
     if not isinstance(observed,dict) or set(observed)!=set(value):raise RuntimeError('INDEPENDENT_EXIT_PACKAGE_QUOTE_MISMATCH:'+field)
     for name,expected_number in value.items():
      actual=observed[name]
      if isinstance(expected_number,(int,float)) and not isinstance(expected_number,bool):
       if not math.isclose(float(actual),float(expected_number),rel_tol=0,abs_tol=1e-8):raise RuntimeError('INDEPENDENT_EXIT_PACKAGE_QUOTE_MISMATCH:'+field+':'+name)
      elif actual!=expected_number:raise RuntimeError('INDEPENDENT_EXIT_PACKAGE_QUOTE_MISMATCH:'+field+':'+name)
    elif observed!=value:raise RuntimeError('INDEPENDENT_EXIT_EVIDENCE_MISMATCH:'+field)
   if out.get('scenario_limit_name') not in (None,exit_s):raise RuntimeError('INDEPENDENT_EXIT_SCENARIO_ID_MISMATCH')
   statuses[(exit_s,expected_attempt['status'])]+=1;family_status[(family,exit_s,expected_attempt['status'])]+=1
   if expected_attempt.get('modeled_net_pnl_premium_units') is not None:completion[(family,exit_s)]+=1
 if len(outi)!=len(si)*len(EXIT_LIMITS):raise RuntimeError('INDEPENDENT_SCENARIO_TOTAL_INVALID')
 management_terminal=collections.Counter((ni[k].get('terminal_disposition') if ci[k[0]]['candidate_identity']['strategy_family'] in FOUR else oi[k].get('terminal_disposition')) for k in si)
 predecessor_terminal=collections.Counter(r.get('terminal_disposition') for r in oi.values())
 if result.get('management_source_terminal_disposition_counts')!=dict(sorted(management_terminal.items())) or result.get('predecessor_foundation_disposition_counts')!=dict(sorted(predecessor_terminal.items())):raise RuntimeError('INDEPENDENT_SOURCE_DISPOSITION_SUMMARY_MISMATCH')
 return {'decision':'SIXTEEN_FAMILY_MODELED_EXIT_INDEPENDENTLY_VALIDATED','errors':0,'candidate_count':395,'entry_scenario_count':1975,'exit_scenario_count':len(EXIT_LIMITS),'output_scenario_rows':len(outi),'source_duplicate_count':0,'source_missing_or_extra_count':0,
  'signaled_entry_scenarios_by_family':dict(sorted(sigrow.items())),
  'management_source_terminal_disposition_counts':dict(sorted(management_terminal.items())),
  'predecessor_foundation_disposition_counts':dict(sorted(predecessor_terminal.items())),
  'exit_status_counts_by_scenario':{s:dict(sorted((st,n) for (ss,st),n in statuses.items() if ss==s)) for s in EXIT_LIMITS},
  'completed_modeled_outcomes_by_family_and_exit_scenario':[{'strategy_family':f,'exit_scenario':s,'count':n} for (f,s),n in sorted(completion.items())],
  'family_status_counts':[{'strategy_family':f,'exit_scenario':s,'status':st,'count':n} for (f,s,st),n in sorted(family_status.items())]}

if __name__=='__main__':
 print(json.dumps(validate(),indent=2,sort_keys=True))
