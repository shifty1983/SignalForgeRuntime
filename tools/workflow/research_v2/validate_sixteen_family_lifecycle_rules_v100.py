"""Independent integrity and policy-math validator for package 568."""
from __future__ import annotations
import collections, hashlib, json, sys
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path.cwd(); sys.path.insert(0,str(ROOT))
from tools.workflow.research_v2 import replay_sixteen_family_lifecycle_rules_v100 as replay
from tools.workflow.owner_authorization import sixteen_family_lifecycle_policy_acceptance_v100 as policy_acceptance
OUT=ROOT/'artifacts/current_run/568_sixteen_family_lifecycle_rule_replay_v100'
NY=ZoneInfo('America/New_York')

def validate(result_override=None):
    pol=policy_acceptance.verify()
    if pol.get('decision')!='APPROVE': raise RuntimeError('POLICY_APPROVAL_NOT_VERIFIED')
    res=result_override if result_override is not None else replay.readj(OUT/'result_v100.json')
    outcomes=replay.readjl(OUT/'lifecycle_outcomes_v100.jsonl'); daily=replay.readjl(OUT/'daily_observations_v100.jsonl')
    if res.get('scenario_count')!=495 or len(outcomes)!=495 or len({x['candidate_key'] for x in outcomes})!=99: raise RuntimeError('ORIGINAL_99_495_COHORT_MISMATCH')
    frozen={(x['candidate_key'],x['scenario']) for x in replay.readjl(OUT/'frozen_candidate_scenarios_v100.jsonl')}
    if frozen!={(x['candidate_key'],x['scenario']) for x in outcomes}: raise RuntimeError('FROZEN_COHORT_BINDING_MISMATCH')
    if res.get('daily_observation_count')!=len(daily) or len(daily)!=4950: raise RuntimeError('DAILY_ROW_COUNT_MISMATCH')
    if len({(x['candidate_key'],x['scenario']) for x in outcomes})!=495: raise RuntimeError('DUPLICATE_SCENARIO_IDENTITY')
    if any(x.get('actual_execution')!='NOT_OBSERVED' or x.get('verified_dollar_outcome') is not None for x in outcomes): raise RuntimeError('REALIZED_OR_DOLLAR_CLAIM')
    if any(x.get('modeled_exit_execution')!='NOT_MODELED_NO_ORDER_OR_FILL' for x in outcomes): raise RuntimeError('EXIT_EXECUTION_CLAIM')
    sessions={r['candidate_session_observation_key']:r for r in replay.readjl(replay.P565/'candidate_session_observations_v100.jsonl') if r.get('candidate_key') in {x['candidate_key'] for x in outcomes}}
    scenario_daily={(r['candidate_key'],r['scenario'],r['observation_session']):r for r in replay.readjl(replay.P565/'daily_scenario_observations_v100.jsonl')}
    candidates={}; scenarios={}
    for dp in sorted((replay.P563/'date_partitions_v100').iterdir()):
        for c in replay.readjl(dp/'candidate_evidence.jsonl'): candidates[c['candidate_identity']['candidate_key']]=c
        for s in replay.readjl(dp/'scenario_results.jsonl'): scenarios[(s['candidate_key'],s['scenario'])]=s
    by_daily={(x['candidate_key'],x['scenario'],x['observation_session']):x for x in daily}
    if len(by_daily)!=len(daily): raise RuntimeError('DUPLICATE_DAILY_IDENTITY')
    trigger_counts=collections.Counter()
    for o in outcomes:
        key,sc=o['candidate_key'],o['scenario']; c=candidates[key]; s=scenarios[(key,sc)]
        if o['strategy_family']!=c['candidate_identity']['strategy_family'] or o['decision_date']!=c['candidate_identity']['decision_date']:
            raise RuntimeError('ORIGINAL_CANDIDATE_IDENTITY_CHANGED')
        if o['prior_terminal_disposition']!='UNSUPPORTED_MANAGEMENT_POLICY': raise RuntimeError('BEFORE_DISPOSITION_NOT_UNSUPPORTED')
        d1=c['candidate_identity']['D_plus_1_session']
        if o['D_plus_1_session']!=d1 or d1<=o['decision_date']: raise RuntimeError('D1_CHRONOLOGY_INVALID')
        if o['source_provenance']['date_D_candidate_evidence_digest']!=replay.digest(c) or o['source_provenance']['date_D1_scenario_source_digest']!=replay.digest(s):
            raise RuntimeError('D_OR_D1_SOURCE_IDENTITY_MISMATCH')
        def leg_provenance(x):
            source=x.get('source_chain_record',{})
            return {'contract_identifier':x.get('contract_identifier'),'quote_timestamp':x.get('quote_timestamp'),
                    'bid':x.get('bid'),'ask':x.get('ask'),'midpoint':x.get('midpoint'),'quote_age_seconds':x.get('quote_age_seconds'),
                    'source_streams':source.get('source_streams',{}),'source_row_sha256':x.get('source_row_sha256'),
                    'source_checkpoint_physical_sha256':x.get('source_checkpoint_physical_sha256')}
        if [leg_provenance(x) for x in c['D_quote_legs']]!=o['source_provenance']['date_D_quote_leg_provenance']:
            raise RuntimeError('DATE_D_QUOTE_PROVENANCE_MISMATCH')
        if [leg_provenance(x) for x in c['D1_quote_legs']]!=o['source_provenance']['date_D1_quote_leg_provenance']:
            raise RuntimeError('DATE_D1_QUOTE_PROVENANCE_MISMATCH')
        expected_ids={x['contract_id'] for x in c['parent_candidate']['legs']}
        for quoted,session in ((c['D_quote_legs'],o['decision_date']),(c['D1_quote_legs'],d1)):
            if {x.get('contract_identifier') for x in quoted}!=expected_ids or len(quoted)!=len(expected_ids): raise RuntimeError('D_OR_D1_EXACT_CONTRACT_MISMATCH')
            cutoff=datetime.combine(date.fromisoformat(session),time(15,45),tzinfo=NY)
            for leg in quoted:
                source_row=leg.get('source_chain_record',{})
                if source_row and source_row.get('contract_id')!=leg.get('contract_identifier'): raise RuntimeError('D_OR_D1_SOURCE_CONTRACT_MISMATCH')
                ts=datetime.fromisoformat(leg['quote_timestamp'])
                if ts.tzinfo is None or ts.astimezone(NY).date().isoformat()!=session or ts.astimezone(NY)>cutoff: raise RuntimeError('D_OR_D1_ASOF_CUTOFF_INVALID')
                bid,ask,mid=float(leg['bid']),float(leg['ask']),float(leg['midpoint'])
                if min(bid,ask,mid)<0 or ask<bid or abs(mid-(bid+ask)/2)>1e-8: raise RuntimeError('D_OR_D1_QUOTE_ARITHMETIC_INVALID')
        for ref in o['daily_observation_history']:
            sess=ref['observation_session']; out=by_daily[(key,sc,sess)]; source=sessions[key+'|'+sess]; drow=scenario_daily[(key,sc,sess)]
            if out['source_candidate_session_digest']!=replay.digest(source) or out['source_daily_observation_digest']!=replay.digest(drow): raise RuntimeError('SUBSEQUENT_QUOTE_SOURCE_DIGEST_MISMATCH')
            if out['leg_observations']!=source['leg_observations']: raise RuntimeError('SUBSEQUENT_QUOTE_LEGS_CHANGED')
            if not (o['decision_date']<d1<sess): raise RuntimeError('SUBSEQUENT_QUOTE_CHRONOLOGY_INVALID')
            if source['candidate_mark_status']=='COMPLETE_PACKAGE_MARK':
                for leg in source['leg_observations']:
                    ts=datetime.fromisoformat(leg['quote_timestamp'])
                    if ts.tzinfo is None or ts.astimezone(NY).date().isoformat()!=sess or ts.astimezone(NY)>datetime.combine(date.fromisoformat(sess),time(15,45),tzinfo=NY): raise RuntimeError('ASOF_CUTOFF_INVALID')
                    if not leg.get('source_row_sha256') or not leg.get('source_checkpoint_physical_sha256'): raise RuntimeError('LEG_SOURCE_IDENTITY_MISSING')
            expected=[]
            entry=s.get('D_package_cashflow_limit_premium_units')
            entry_ok=entry is not None and s.get('classification_with_inside_spread_assumption') in replay.ENTRY_CLASSES
            if entry_ok and source['candidate_mark_status']=='COMPLETE_PACKAGE_MARK':
                mark=source.get('signed_quote_side_mark_premium_units'); debit=abs(float(entry)); fam=o['strategy_family']; legs=c['parent_candidate']['legs']; gain=float(mark)-debit
                if fam.endswith('butterfly'):
                    strikes=sorted(float(x['strike']) for x in legs); outer=min(float(legs[0]['quantity']),float(legs[-1]['quantity']))
                    width=(strikes[-1]-strikes[1])*outer; target=.5*max(width-debit,0.0)
                else: target=.5*debit
                if gain>=target: expected.append('PROFIT_TARGET_OBSERVED_AT_EOD')
                if gain<=-.5*debit: expected.append('STOP_THRESHOLD_OBSERVED_AT_EOD')
                expiry=min(date.fromisoformat(x['expiration']) for x in legs)
                if (expiry-date.fromisoformat(sess)).days<=7: expected.append('DTE_THRESHOLD_OBSERVED_AT_EOD')
            if out['signal_types']!=expected: raise RuntimeError('INDEPENDENT_SIGNAL_MATH_MISMATCH')
            for signal in expected: trigger_counts[signal]+=1
            if out['signal_evaluation'] is not None and out['signal_evaluation']['signal_types']!=expected: raise RuntimeError('POLICY_LAYER_SIGNAL_PARITY_FAILURE')
    if res.get('actual_execution_records')!=0 or res.get('verified_dollar_outcomes')!=0 or res.get('full_universe_materialized') is not False: raise RuntimeError('SCOPE_OR_VALUATION_INVARIANT')
    return {'decision':'SIXTEEN_FAMILY_LIFECYCLE_REPLAY_VALIDATED','candidate_count':99,'scenario_count':495,'daily_observation_count':4950,'signal_count_by_type':dict(sorted(trigger_counts.items())),'errors':0}

if __name__=='__main__': print(json.dumps(validate(),sort_keys=True,indent=2))
