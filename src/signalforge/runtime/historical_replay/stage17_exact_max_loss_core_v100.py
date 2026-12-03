from __future__ import annotations
from typing import Any, Mapping, Sequence
from signalforge.engines.portfolio_construction.defined_risk_capital_authority_v100 import normalize_leg, derive

def derive_exact_max_loss_rows(stage16_rows: Sequence[Mapping[str, Any]], execution_lookup: Mapping[tuple[str, int], Mapping[str, Any]], multiplier_lookup: Mapping[str, float], decision_date: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Pure Stage-17 core invoking the accepted defined-risk derive implementation."""
    out=[]; missing=nonfinite=negative=formula=multiplier=unsupported=0
    for accepted in stage16_rows:
        key=(str(accepted['candidate_key']),int(accepted['horizon_days'])); execution=execution_lookup.get(key)
        if execution is None: missing += 1; continue
        fill=execution.get('execution_fill',{})
        if fill.get('status')!='MODELED':
            out.append({'candidate_key':accepted['candidate_key'],'horizon_days':accepted['horizon_days'],'decision_date':decision_date,'status':fill.get('status')}); continue
        try:
            legs=[]
            for leg in fill['preallocation_observation_handoff']['legs']:
                cid=str(leg['contract_identifier']); parts=cid.split('|')
                if cid not in multiplier_lookup: raise KeyError(cid)
                legs.append(normalize_leg(contract_identifier=cid,side_value=leg['action'],right_value=parts[2],strike_value=float(parts[3]),quantity=leg['structure_leg_quantity'],bid=leg['decision_bid'],ask=leg['decision_ask'],multiplier=multiplier_lookup[cid],multiplier_source='accepted_historical_physical_authority'))
            value=derive(legs).get('exact_max_loss_dollars')
            if value is None: unsupported += 1
            elif float(value)!=float(value): nonfinite += 1
            elif float(value)<0: negative += 1
            out.append({'candidate_key':accepted['candidate_key'],'horizon_days':accepted['horizon_days'],'decision_date':decision_date,'status':'ACCEPTED','exact_max_loss_dollars':value,'owner':'defined_risk_capital_authority_v100::derive','multiplier_authority':'accepted_historical_physical_authority'})
        except KeyError: multiplier += 1
        except (TypeError,ValueError): formula += 1
    return out, {'missing':missing,'nonfinite':nonfinite,'negative':negative,'formula_failures':formula,'multiplier_failures':multiplier,'unsupported':unsupported}
