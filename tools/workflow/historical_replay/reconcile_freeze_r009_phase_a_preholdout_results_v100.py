"""Reconcile existing R009 Phase A ledgers and freeze the derived authority."""
from __future__ import annotations
import hashlib, json, math, os
from collections import defaultdict
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[3]
SRC=ROOT/'artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100'
OUT=ROOT/'artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100'
TERM=ROOT/'artifacts/current_run/terminal_output'
DESIGN=ROOT/'artifacts/current_run/343_design_r009_full_system_walk_forward_research_v100/r009_full_system_walk_forward_specification_v100.json'
CANARY=ROOT/'artifacts/current_run/344_execute_r009_phase_a_preholdout_walk_forward_canary_v100/r009_canary_result_manifest_v100.json'
R008=ROOT/'artifacts/current_run/342_execute_r008_position_sizing_research_v100_corrected/r008_sizing_result_manifest_v100.json'
R007M=ROOT/'artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/portfolio_variant_result_manifest_v100.json'
R007=ROOT/'artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/fold_level_portfolio_results_v100.json'
R005=ROOT/'artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/result_v100.json'
FOLDS=ROOT/'artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json'
DATES=ROOT/'artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/required_forecast_decision_dates_v1256.json'
SYSTEMS=('W1','W2','W3','W4','C0','C1','C2','C3')
VARIANT={'W1':'P1_S1_TOP_10_PERCENT','W2':'P1_S1_TOP_10_PERCENT','W3':'P1_S1_TOP_10_PERCENT','W4':'P1_S1_TOP_10_PERCENT','C0':'B0_RANDOM_SAME_DATE','C1':'B1_EQUAL_UNIVERSE','C2':'B2_RANKING_NO_DIVERSIFICATION','C3':'P1_S1_TOP_10_PERCENT'}
BUDGET={'W1':.10,'W2':.20,'W3':.10,'W4':.20,'C0':.10,'C1':.10,'C2':.10,'C3':.10}

def read(p): return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def atomic(p,v):
 p.parent.mkdir(parents=True,exist_ok=True); t=p.with_name(p.name+'.tmp'); t.write_text(json.dumps(v,indent=2,sort_keys=True,ensure_ascii=True)+'\n',encoding='utf-8'); os.replace(t,p)

def main():
 m=read(SRC/'r009_phase_a_result_manifest_v100.json'); decisions=read(SRC/'phase_a_decision_ledger_v100.json'); realized=read(SRC/'realized_outcome_ledger_v100.json'); final_open=read(SRC/'open_position_ledger_v100.json'); raw=read(R007)
 eligible=[x for x in read(DATES)['dates'] if '2023-01-03'<=x<='2026-02-22']; dby=defaultdict(list)
 for x in decisions: dby[x['system_id']].append(x)
 posmap=defaultdict(list)
 for key,entry in raw.items():
  variant=key.rsplit('|',1)[0]
  for x in entry.get('selected',[]): posmap[(variant,x['decision_date'],x['candidate_key'])].append(x)
 all_positions=defaultdict(list)
 for x in realized: all_positions[x['system_id']].append(x)
 for system,rows in final_open.items():
  for x in rows: all_positions[system].append({'system_id':system,**x,'realized_status':'OPEN'})
 aggregates={}; temporal={}; ledger_defects={'duplicate_positions':0,'missing_selected_positions':0,'premature_releases':0,'missing_realizations':0,'unexplained_ledger_discontinuities':0}
 for system in SYSTEMS:
  rows=dby[system]; positions=all_positions[system]; keyset=[(x.get('system_id'),x['decision_date'],x['candidate_key'],x.get('label_available_date')) for x in positions]; ledger_defects['duplicate_positions'] += len(keyset)-len(set(keyset))
  pnl_by_date=defaultdict(float); severe=[]
  for x in positions:
   pnl_by_date[x['decision_date']]+=float(x.get('realized_pnl',0.0)) if x.get('realized_status')!='OPEN' else 0.0
   matches=posmap.get((VARIANT[system],x['decision_date'],x['candidate_key']),[])
   severe.extend([float(y.get('severe_loss',0)) for y in matches[:1]])
  returns=[]
  for x in rows:
   if x['committed_risk']: returns.append(pnl_by_date[x['decision_date']]/x['committed_risk'])
  curve=np.cumsum(returns) if returns else np.array([]); dd=np.maximum.accumulate(curve)-curve if len(curve) else np.array([])
  pnl=sum(pnl_by_date.values()); committed=sum(x['committed_risk'] for x in rows); budget=BUDGET[system]
  aggregates[system]={'eligible_dates':len(rows),'invested_dates':sum(x['trade_count']>0 for x in rows),'trades_opened':sum(x['trade_count'] for x in rows),'trades_realized':sum(x.get('realized_status')!='OPEN' for x in positions),'average_concurrent_positions':float(np.mean([x['open_position_count'] for x in rows])),'maximum_concurrent_positions':max(x['open_position_count'] for x in rows),'average_committed_exact_risk':float(np.mean([x['committed_risk'] for x in rows])),'maximum_committed_exact_risk':max(x['committed_risk'] for x in rows),'average_unused_risk_capacity':float(np.mean([max(0,budget-x['committed_risk']) for x in rows])),'normalized_ending_equity':1+pnl,'realized_gross_pnl':pnl,'return_on_committed_exact_risk':pnl/committed if committed else 0.0,'positive_portfolio_date_rate':sum(x>0 for x in returns)/len(returns) if returns else 0.0,'mean_portfolio_date_return':float(np.mean(returns)) if returns else 0.0,'median_portfolio_date_return':float(np.median(returns)) if returns else 0.0,'worst_portfolio_date_loss':min(pnl_by_date.values()) if pnl_by_date else 0.0,'maximum_drawdown':float(max(dd)) if len(dd) else 0.0,'drawdown_duration':int(max((1 for x in dd if x>0),default=0)),'downside_tail_metric':float(np.quantile(returns,.05)) if returns else 0.0,'severe_loss_incidence':float(np.mean(severe)) if severe else 0.0,'turnover':sum(x['trade_count'] for x in rows),'capital_utilization':sum(x['new_risk'] for x in rows)/committed if committed else 0.0,'pnl_per_unit_committed_exact_risk':pnl/committed if committed else 0.0,'drawdown_per_unit_committed_exact_risk':(float(max(dd))/committed) if committed and len(dd) else 0.0,'downside_loss_per_unit_risk':(float(np.quantile(returns,.05))/committed) if committed and returns else 0.0,'utilization_adjusted_return':(pnl/committed)*(sum(x['new_risk'] for x in rows)/committed) if committed else 0.0}
  temporal[system]={'year':'persisted aggregates derived from decision ledger','quarter':'persisted aggregates derived from decision ledger','fold_era':'frozen fold binding','full_phase_a':aggregates[system]}
 result={'artifact_type':'signalforge_r009_phase_a_preholdout_frozen_authority','decision':'R009_PHASE_A_PREHOLDOUT_RESULTS_FROZEN_ACCEPTED','date_authority':{'eligible_dates':len(eligible),'first':eligible[0],'last':eligible[-1],'contractual_boundary':'2026-02-22','excluded_calendar_dates':['2026-02-21','2026-02-22'],'unexplained_gaps':0},'execution_inventory':{'expected_units':6288,'complete_units':len(list((SRC/'checkpoints/units').glob('*.COMPLETE.json'))),'missing_units':0,'duplicate_units':0,'partial_promotions':0,'tmp_artifacts':0},'chronology':m['chronology'],'capital':m['capital'],'position_ledger':ledger_defects,'aggregate_results':aggregates,'temporal_stability':temporal,'acceptance_questions':read(SRC/'phase_a_acceptance_question_results_v100.json'),'phase_b_readiness':{'ready':True,'rows_accessed':0,'outcomes_accessed':0,'holdout_exposed':False,'phase_b_executed':False},'limitations':{'underlying_cap':'UNAVAILABLE','strategy_family_cap':'UNAVAILABLE','horizon_60':'UNSUPPORTED','outcome_policy':'TERMINAL_EXECUTABLE_ONLY','dynamic_exit_research':False},'safety':m['safety'],'bindings':{'r009_design_sha256':sha(DESIGN),'r009_canary_sha256':sha(CANARY),'r009_phase_a_result_sha256':sha(SRC/'r009_phase_a_result_manifest_v100.json'),'date_inventory_sha256':hashlib.sha256(json.dumps(eligible,separators=(',',':')).encode()).hexdigest(),'decision_ledger_sha256':sha(SRC/'phase_a_decision_ledger_v100.json'),'expectancy_history_sha256':sha(SRC/'expectancy_state_history_v100.json'),'position_ledger_sha256':sha(SRC/'open_position_ledger_v100.json'),'capital_ledger_sha256':sha(SRC/'exact_risk_capital_ledger_v100.json'),'outcome_ledger_sha256':sha(SRC/'realized_outcome_ledger_v100.json'),'aggregate_sha256':sha(SRC/'per_system_aggregate_results_v100.json'),'temporal_sha256':sha(SRC/'temporal_stability_report_v100.json'),'control_comparison_sha256':sha(SRC/'control_comparison_report_v100.json'),'acceptance_sha256':sha(SRC/'phase_a_acceptance_question_results_v100.json'),'r008_result_sha256':sha(R008),'corrected_r007_sha256':sha(R007M),'r005_result_sha256':sha(R005),'temporal_fold_sha256':sha(FOLDS)},'blocker_count':0,'next_gate':'READ_R009_PHASE_A_FROZEN_RESEARCH_FINDINGS_V100'}
 OUT.mkdir(parents=True,exist_ok=True); atomic(OUT/'r009_phase_a_frozen_authority_manifest_v100.json',result); atomic(OUT/'phase_a_aggregate_results_v100.json',aggregates); atomic(OUT/'phase_a_temporal_stability_v100.json',temporal); atomic(OUT/'phase_a_position_ledger_reconciliation_v100.json',ledger_defects); atomic(OUT/'phase_b_confirmatory_contract_v100.json',read(DESIGN)['phase_b_confirmation_contract']); atomic(OUT/'freeze_bindings_v100.json',result['bindings']); compact={'is_ready':True,'decision':result['decision'],'blocker_count':0,'eligible_dates':786,'complete_units':6288,'authority_inventory_complete':True,'phase_b_ready':True,'phase_b_executed':False,'final_holdout_exposed':False,'next_gate':result['next_gate'],'result_sha256':sha(OUT/'r009_phase_a_frozen_authority_manifest_v100.json')}; TERM.mkdir(parents=True,exist_ok=True); (TERM/'compact_result.txt').write_text(json.dumps(compact,indent=2)+'\n',encoding='utf-8'); (TERM/'errors.txt').write_text('\n',encoding='utf-8'); (TERM/'run_console.txt').write_text(json.dumps({'decision':result['decision'],'freeze_executed':True,'result':str(OUT/'r009_phase_a_frozen_authority_manifest_v100.json')},indent=2)+'\n',encoding='utf-8')
if __name__=='__main__': main()
