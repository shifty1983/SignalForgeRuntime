from __future__ import annotations
import math
from typing import Any, Mapping, Sequence

def accept_expected_attempt_rows(stage15_rows: Sequence[Mapping[str, Any]], decision_date: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Accept only Stage-15 expected-attempt values whose costs are USD-bound."""
    out=[]; formula=nonfinite=missing=probability=unvalued=0
    for row in stage15_rows:
        fill=row.get('execution_fill',{})
        if fill.get('status') != 'MODELED':
            out.append({'candidate_key':row['candidate_key'],'horizon_days':row['horizon_days'],'decision_date':decision_date,'status':fill.get('status')}); continue
        try:
            prior=fill.get('structural_execution_prior') or {}
            dollar_costs=fill.get('execution_cost_dollarization') or {}
            structural_dollars=dollar_costs.get('structural_costs') or {}
            if (
                dollar_costs.get('marketable_quote_cost_status') != 'VERIFIED_DOLLARS'
                or structural_dollars.get('status') != 'VERIFIED_DOLLARS'
                or fill.get('expected_attempt_cost_status') != 'VERIFIED_DOLLARS'
            ):
                unvalued += 1
                out.append({'candidate_key':row['candidate_key'],'horizon_days':row['horizon_days'],'decision_date':decision_date,'status':'UNVALUED_EXECUTION_COST_AUTHORITY','reason':dollar_costs.get('status') or 'USD_COST_BINDING_INCOMPLETE','stage15_execution_model_class':fill.get('model_class')})
                continue
            p=float(prior['structure_full_fill_probability_independence_prior'])
            ep=float(row['objectives']['expected_pnl'])
            slip=float(structural_dollars['expected_entry_slippage_dollars'])
            leg=float(structural_dollars['expected_legging_cost_proxy_dollars'])
            actual=float(fill['expected_attempt_pnl_after_modeled_execution_dollars'])
            expected=p*(ep-slip)-leg
            nonfinite += int(not all(math.isfinite(x) for x in (p,ep,slip,leg,actual,expected))); probability += int(p<0 or p>1); formula += int(abs(actual-expected)>1e-12)
            out.append({'candidate_key':row['candidate_key'],'horizon_days':row['horizon_days'],'decision_date':decision_date,'status':'ACCEPTED','expected_attempt_pnl_dollars':actual,'expected_attempt_cost_unit':'USD','stage15_execution_model_class':fill.get('model_class'),'fill_probability_class':prior.get('model_class','STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED')})
        except (KeyError,TypeError,ValueError):
            missing += 1
    return out, {'formula_mismatches':formula,'nonfinite':nonfinite,'missing_inputs':missing,'probability_failures':probability,'unvalued_cost_authority':unvalued}
