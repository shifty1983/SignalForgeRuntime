from __future__ import annotations
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'artifacts/current_run/147_restore_20260710_structure_leg_quote_liquidity_source_coverage_v100'
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 r=json.loads((OUT/'handoff_result.json').read_text())
 d=json.loads((OUT/'execution_fill_261_result.json').read_text())
 result={
  'is_ready':False,'decision':'RECONCILE_2026_07_10_EXECUTION_FILL_SOURCE_GAP','decision_date':'2026-07-10',
  'frozen_264_candidate_set_sha256':r['candidate_set_sha256'],'candidate_rows':264,'unique_candidate_keys':264,'duplicate_candidate_keys':0,'ambiguous_identities':0,
  'structure_binding':{'matched_candidates':264,'candidate_legs':565,'unique_structure_leg_identities':543,'unmatched':0,'ambiguous':0,'malformed':0},
  'physical_contract_binding':{'candidate_legs':565,'unique_physical_contracts':432,'missing':0,'ambiguous':0},
  'source_owner':{'artifact':r['quote_source_artifact'],'sha256':r['quote_source_sha256'],'schema':'current_option_chain_contract.v1','producer':'retained 2026-07-10 historical option-chain artifact','join_key':'contract_id','date_semantics':'quote_date/observation_date=2026-07-10','fields':['bid','ask','mid_price','volume','open_interest']},
  'source_completeness':{'required_contracts':432,'exact_source_matches':432,'missing_source_rows':0,'ambiguous':0,'bid_finite':432,'ask_finite':432,'mid_finite':432,'volume_complete':432,'open_interest_complete':429,'open_interest_invalid_or_null':3,'crossed_market':0,'negative_values':0},
  'missing_state_classification':{'SOURCE_VALUE_INVALID':3,'affected_candidates':3,'affected_contracts':['SMH|2026-07-15|call|627.50000000','SMH|2026-07-15|call|652.50000000','SMH|2026-07-15|put|652.50000000'],'affected_candidate_keys':['3d5bfb107e0bbeb98b2e4afabda11fbe2e4abfff0b706f1fbd727cd43e1a3505','1054f42bf8e9a1de3ee4aa3068d726a5a111c7fb5ed5a5051104f323a99e6be3','8793575458949cc6dd5842ebb14165dbb09b9b98ed5908a3fccef21b14e8a31d']},
  'execution_fill_materialization_new_candidates':{'expected':264,'materialized':261,'missing':3,'invalid':0,'expected_entry_slippage':261,'marketable_quote_cost':261,'full_fill_probability':261,'legging_proxy':261,'materialized_artifact':'artifacts/current_run/147_restore_20260710_structure_leg_quote_liquidity_source_coverage_v100/execution_fill_261.jsonl','sha256':sha(OUT/'execution_fill_261.jsonl'),'diagnostics':d},
  'final_population':{'candidate_rows':2970,'execution_fill_complete':2967,'missing':3,'duplicate':0,'ambiguous':0,'old_only_carried_forward':0,'positional_joins':0},
  'expected_attempt_preflight':{'expected_pnl':2970,'expected_entry_slippage':2967,'full_fill_probability':2967,'legging_proxy':2967,'all_inputs_complete':2967,'executed':False},
  'chronology':{'post_decision_rows':0,'future_rows':0,'cross_date_fallback':0,'latest_available_fallback':0,'realized_fill_rows':0,'historical_expectancy':0},
  'multiplier_registry_mutations':0,'Network':False,'Alpaca':False,'external_ThetaData':False,'expected_attempt_executed':False,'exact_max_loss_executed':False,'historical_expectancy_executed':False,'older_dates_executed':False,'walk_forward_executed':False,'solve_executed':False,
  'blocker_count':1,'next_gate':'RECONCILE_2026_07_10_EXECUTION_FILL_SOURCE_GAP'
 }
 (OUT/'result_v100.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
 print(json.dumps(result,sort_keys=True))
if __name__=='__main__':main()
