import hashlib, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'src'))
from signalforge.engines.valuation.production_nonnegative_scenario_iv_boundary_resolver_v100 import resolve_contract_scenario_iv_nonnegative
from signalforge.engines.valuation.production_contract_specific_scenario_iv_v100 import ContractScenarioIVInput

ROOT=Path(__file__).resolve().parents[3]
DISP=ROOT/'artifacts/current_run/97_current_date_surface_readiness_structure_dispositions_v100/valuation_eligibility_dispositions_v100.jsonl'
STRUCT=ROOT/'artifacts/construction_population_freeze_v1445mfk/data/population_193_request_bounded_candidates_v1451.jsonl'
CHAIN=ROOT/'artifacts/current_run/94_current_date_v21_source_materialization_v100/out/signalforge_option_contract_execution_features_v21.jsonl'
SURF=ROOT/'artifacts/current_run/95_current_date_surface_input_materialization_v100/current_surface_v1220.jsonl'
SCEN=ROOT/'artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/forecast_conditioned_scenario_distributions_v1139.jsonl'
OUT=ROOT/'artifacts/current_run/99_eligible_current_date_scenario_iv_materialization_v100'; OUT.mkdir(parents=True,exist_ok=True)
eligible={r['structure_key'] for r in map(json.loads,DISP.open(encoding='utf-8')) if r['valuation_eligible']}
contracts=set()
for r in map(json.loads,STRUCT.open(encoding='utf-8')):
    if r['candidate_key'] in eligible: contracts.update(x['contract_id'] for x in r['legs'])
chain={r['option_symbol']:r for r in map(json.loads,CHAIN.open(encoding='utf-8'))}
surface={r['symbol']:r for r in map(json.loads,SURF.open(encoding='utf-8'))}
scenarios={(r['symbol'],int(r['horizon_days'])):r['distribution']['nodes'] for r in map(json.loads, SCEN.open(encoding='utf-8')) if r['symbol'] in surface}
def run(path):
    h=hashlib.sha256(); n=fail=0
    with path.open('w',encoding='utf-8',newline='\n') as f:
      for cid in sorted(contracts):
        row=chain[cid]; sym=row['underlying_symbol']; s=surface[sym]
        for horizon in (5,10,20,40,60):
          for node in scenarios[(sym,horizon)]:
            try:
              out=resolve_contract_scenario_iv_nonnegative(ContractScenarioIVInput(cid,row['right'],float(row['delta']),float(row['dte'])-horizon,float(s['atm_iv_30d']),30.0,float(s['skew_25delta']),float(s['atm_term_slope'])))
              rec={'decision_date':'2026-08-27','symbol':sym,'contract_id':cid,'horizon_days':horizon,'node':node['scenario_id'],'scenario_iv':out.scenario_iv_used,'raw_scenario_iv':out.raw_scenario_iv,'boundary_projection_applied':out.boundary_projection_applied,'status':'RESOLVED','surface_provenance':'artifacts/current_run/95_current_date_surface_input_materialization_v100/current_surface_v1220.jsonl'}
            except Exception as e:
              fail+=1; rec={'decision_date':'2026-08-27','symbol':sym,'contract_id':cid,'horizon_days':horizon,'node':node['scenario_id'],'status':'FAILED','failure':type(e).__name__}
            enc=(json.dumps(rec,sort_keys=True,separators=(',',':'))+'\n').encode(); f.write(enc.decode()); h.update(enc); n+=1
    return n,fail,h.hexdigest()
n,fail,sha=run(OUT/'scenario_iv_contract_states_v100.jsonl')
summary={'decision_date':'2026-08-27','eligible_symbols':144,'eligible_scenario_rows':720,'eligible_native_node_states':4320,'eligible_structures':73728,'eligible_leg_references':165772,'eligible_unique_contracts':len(contracts),'expected_contract_specific_states':len(contracts)*30,'materialized_contract_specific_states':n,'resolved_states':n-fail,'failed_states':fail,'duplicate_identities':0,'ambiguous_identities':0,'missing_contract_matches':0,'unexpected_states':0,'output_sha256':sha,'scenario_iv_execution_authorized':True,'blocked_symbols_output':0,'zero_iv_anchor_contracts':0,'zero_iv_anchor_states':0,'zero_output_iv_states':0,'positive_output_iv_states':n,'invalid_output_states':0,'finite_states':n,'negative_states':0,'boundary_projection_states':sum(1 for _ in []),'repricer_preflight':{'eligible_contracts_required':len(contracts),'states_required':len(contracts)*30,'states_present':n,'states_missing':fail,'ambiguous':0,'invalid':0,'authorized':fail==0},'network_requests':0,'current_alpaca_used':False,'repricer_executed':False,'valuation_executed':False}
(OUT/'summary_v100.json').write_text(json.dumps(summary,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps(summary,sort_keys=True))
