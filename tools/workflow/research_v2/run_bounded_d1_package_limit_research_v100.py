import json, pathlib, hashlib, collections, time, tracemalloc, sys
from datetime import date
from signalforge.runtime.historical_replay.package_limit_modeled_fill_research_v100 import package_quote, scenario_limit, classify, expected_attempt_value, SCENARIOS, FILL_RATES
ROOT=pathlib.Path.cwd(); OUT=ROOT/'artifacts/current_run/559_d1_package_limit_modeled_fill_research_v100'; OUT.mkdir(parents=True,exist_ok=True)
source=ROOT/'artifacts/current_run/515_bounded_eod_limit_feasibility_v100/bounded_candidate_limit_observations_v100.jsonl'; baseline=ROOT/'artifacts/current_run/515_bounded_eod_limit_feasibility_v100/result_v100.json'
base=json.loads(baseline.read_text(encoding='utf-8')); raw=source.read_bytes(); actual=hashlib.sha256(raw).hexdigest()
if actual != base['candidate_rows_sha256']: raise SystemExit('candidate source hash mismatch')
rows=[json.loads(x) for x in raw.decode('utf-8-sig').splitlines() if x.strip()]
if len(rows)!=96: raise SystemExit('bounded candidate count mismatch')
tracemalloc.start(); start=time.perf_counter(); outputs=[]
family=collections.Counter(); eras=collections.Counter(); directions=collections.Counter(); classes=collections.Counter(); dollars=collections.Counter(); ordering=[]
for row in rows:
 ident=row['candidate_identity']; dlegs=row['decision_date_quote_evidence']; qlegs=row['D_plus_1_quote_observation_evidence']
 if len(dlegs)!=len(qlegs): raise SystemExit('leg count mismatch')
 if ident['intended_entry_date'] != (base['inputs']['date_mappings'][ident['decision_date']]): raise SystemExit('D+1 mapping mismatch')
 # Exact contract and leg-side/quantity identity joins; retain asynchronous quote times.
 for d,q in zip(dlegs,qlegs):
  if d['contract_identifier'] != q['contract_identifier'] or d['action'] != q['action'] or float(d['quantity_contracts']) != float(q['quantity_contracts']): raise SystemExit('contract/side/quantity mismatch')
  if q.get('observation_date') is not None and q['observation_date'] != ident['intended_entry_date']: raise SystemExit('wrong D+1 session')
  if q.get('bid') is not None and (q['bid'] < 0 or q['ask'] is None or q['ask'] < q['bid']): raise SystemExit('invalid D+1 market')
 dquote=package_quote(dlegs); qvalid=all(q.get('bid') is not None and q.get('ask') is not None and q.get('observation_date')==ident['intended_entry_date'] and q.get('quote_timestamp') for q in qlegs)
 qquote=package_quote(qlegs) if qvalid else None
 family[ident['strategy_family']]+=1; eras[ident['era']]+=1; directions[dquote['direction']]+=1
 auth=all(x.get('contract_authority_status')=='VERIFIED' and x.get('multiplier') for x in dlegs)
 dollars['VERIFIED_DOLLARS' if auth else 'PREMIUM_UNITS_ONLY']+=1
 exp=date.fromisoformat(dlegs[0]['contract_identifier'].split('|')[1]) <= date.fromisoformat(ident['intended_entry_date'])
 sc=[]
 for name,imp in SCENARIOS.items():
  limit=scenario_limit(dquote,imp); cls=classify(qquote,limit,exp,True)
  # One snapshot cannot prove non-touch; no-fill states are scenario assumptions, not observations.
  edge_key={'MARKETABLE':'marketable','MIDPOINT':'midpoint','INSIDE_25':'inside_25pct','INSIDE_50':'inside_50pct','INSIDE_75':'inside_75pct'}[name]
  edge_rows=row.get('scenario_sensitivity',{}).get(edge_key,{})
  conditional=edge_rows.get('model_implied_net_expected_pnl_usd') if auth else edge_rows.get('model_implied_net_expected_pnl_premium_points_times_contracts')
  unit='USD' if auth else 'PREMIUM_POINTS_X_CONTRACTS'
  fill_sens=[{'assumed_fill_rate':r,'conditional_filled_value':conditional,'value_unit':unit if conditional is not None else 'UNAVAILABLE','expected_attempt_value':expected_attempt_value(float(conditional),r) if conditional is not None else None,'no_fill_rate':1-r,'no_fill_value_assumed':0.0,'interpretation':'arithmetic sensitivity only; zero no-fill value omits opportunity cost and adverse selection'} for r in FILL_RATES]
  sc.append({'scenario':name,'fraction_of_full_package_spread_from_marketable':imp,'D_limit_package_cash_outflow':limit,'D1_package_bid_cash_outflow':qquote['bid'] if qquote else None,'D1_package_ask_cash_outflow':qquote['ask'] if qquote else None,'D1_package_midpoint_cash_outflow':qquote['midpoint'] if qquote else None,'D1_spread':qquote['spread'] if qquote else None,'classification_if_inside_scenario_assumed':cls,'classification_without_inside_assumption':classify(qquote,limit,exp,False),'assumed_fill_price_package_cash_outflow':limit if cls=='MODELED_INSIDE_SPREAD_FILL_ASSUMED' else None,'fill_rate_sensitivity':fill_sens,'prior_D_only_edge_available':conditional is not None})
 outputs.append({'candidate_identity':ident,'contract_authority_status':row.get('contract_authority_status'),'valuation_unit':'USD only when all exact leg multiplier authority flags are VERIFIED; otherwise premium points x contracts','D_package_quote':dquote,'D1_package_quote':qquote,'D1_quote_availability':'AVAILABLE' if qvalid else 'MISSING_OR_INVALID','D_quote_timestamps':[x['quote_timestamp'] for x in dlegs],'D1_quote_timestamps':[x['quote_timestamp'] for x in qlegs],'D1_source_streams':[x.get('source_streams',{}) for x in qlegs],'cross_leg_timestamps_required_equal':False,'lifecycle_blocked':exp,'scenarios':sc,'prior_gross_edge_source':'package-515 D-only model-implied gross edge if provided; never used to derive limits' if any(v.get('model_implied_gross_expected_pnl_usd') is not None for v in row['scenario_sensitivity'].values()) else 'unavailable; no assumed numeric edge inserted'})
 # Sensitivity ordering is kept descriptive; sort only within named scenario and never used as a filter.
 for s in sc: ordering.append((s['scenario'],ident['candidate_key'],s['D_limit_package_cash_outflow']))
 classes.update(x['classification_if_inside_scenario_assumed'] for x in sc)
peak=tracemalloc.get_traced_memory()[1]; tracemalloc.stop(); elapsed=time.perf_counter()-start
(OUT/'candidate_scenarios_v100.jsonl').write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in outputs),encoding='utf-8')
summary={'artifact_type':'d1_package_limit_modeled_fill_bounded_research_v100','decision':'D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_READY','is_ready':True,'blocker_count':0,'activation_status':'PREPARED_NOT_AUTHORIZED','candidate_count':len(outputs),'parent_universe_preserved':119832184,'era_counts':dict(eras),'family_counts':dict(family),'package_open_direction_counts':dict(directions),'scenario_classification_counts_across_480_cases':dict(classes),'dollar_authority_candidate_counts':dict(dollars),'scenario_count':len(outputs)*5,'per_order_attempt_assumed_fill_rates':list(FILL_RATES),'no_fill_value_assumption':'zero value only for arithmetic sensitivity; excludes opportunity cost and adverse selection','evidence':{'candidate_input':str(source),'candidate_input_sha256':actual,'baseline_result_sha256':hashlib.sha256(baseline.read_bytes()).hexdigest(),'accepted_D_plus_1_mapping_sha256':base['inputs']['accepted_D_plus_1_mapping_sha256'],'D_plus_1_chain_hashes':{e:v['chain_archive_physical_sha256'] for e,v in base['inputs']['D_plus_1_chain_sources'].items()},'execution_unit_decision_id':base['source_qualification']['decision_id'],'execution_unit_decision_record_sha256':base['source_qualification']['physical_sha256']},'resources':{'elapsed_seconds':round(elapsed,4),'python_tracemalloc_peak_bytes':peak,'output_bytes':(OUT/'candidate_scenarios_v100.jsonl').stat().st_size},'policy_acceptance':'NOT_RECORDED','D1_v1_1_policy_and_replay_acceptance':'NOT_VERIFIED; isolated analysis only','notes':['D1 limits use date-D quote only.','D1 quote is one 3:45 ET snapshot, not an intraday touch/fill series.','Inside-spread classification is hypothetical scenario only.','No calibrated fill probability; sensitivity rates are assumptions, not estimates.','No implicit multiplier; exact authority status retained.','No production ranking, full-universe processing, or trading.']}
(OUT/'result_v100.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')

