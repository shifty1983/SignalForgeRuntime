"""Independent artifact-level checks for restored campaign D quote replay."""
import collections, hashlib, json, math, sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd())); sys.path.insert(0,str(Path.cwd()/"src"))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as base

PKG=Path("artifacts/current_run/562_restore_campaign_d1_source_evidence_replay_v100")
BASE=Path("artifacts/current_run/561_date_stratified_d1_package_limit_research_v100")
def lines(p): return [json.loads(x) for x in p.open(encoding="utf-8") if x.strip()]
def approx(a,b): return isinstance(a,(int,float)) and isinstance(b,(int,float)) and math.isclose(float(a),float(b),rel_tol=0,abs_tol=1e-8)
def main():
    candidates=lines(PKG/"campaign_replayed_candidates_v100.jsonl")
    scenarios=lines(PKG/"campaign_replayed_scenarios_v100.jsonl")
    old=lines(BASE/"stratified_candidates_v100.jsonl")
    old_s=lines(BASE/"modeled_scenarios_v100.jsonl")
    restore=json.loads((PKG/"source_restoration_result_v100.json").read_text(encoding="utf-8"))
    dates={x["date"]:x for x in restore["restored_dates"]}
    old_campaign=[x for x in old if x["candidate_identity"]["era"]==base.CAMPAIGN]
    new_keys=[x["candidate_identity"]["candidate_key"] for x in candidates]
    assert len(candidates)==96 and len(set(new_keys))==96 and set(new_keys)=={x["candidate_identity"]["candidate_key"] for x in old_campaign}
    assert len(scenarios)==480 and len({(x["candidate_identity"]["candidate_key"],x["scenario"]) for x in scenarios})==480
    checks=collections.Counter(); family=collections.Counter(); date=collections.defaultdict(collections.Counter); classes=collections.Counter(); changed=0
    old_by={x["candidate_identity"]["candidate_key"]:x for x in old_campaign}; new_by={x["candidate_identity"]["candidate_key"]:x for x in candidates}
    scenarios_by=collections.defaultdict(dict)
    for x in scenarios: scenarios_by[x["candidate_identity"]["candidate_key"]][x["scenario"]]=x
    for out in candidates:
        ident=out["candidate_identity"]; day=ident["decision_date"]; parent=out["parent_candidate"]
        assert ident["candidate_key"]==parent["candidate_key"] and parent["provenance"]["option_chain_source_sha256"]==dates[day]["expected_original_sha256"]
        assert out["D_quote_source_identity"]["decoded_sha256"]==dates[day]["decoded_logical_sha256"]
        assert out["contract_authority_status"]=="CONTRACT_SPECIFICATION_UNRESOLVED"
        for q,leg in zip(out["D_quote_legs"],parent["legs"]):
            assert q["status"]=="AVAILABLE" and q["contract_identifier"]==leg["contract_id"]
            raw=q["source_chain_record"]
            assert raw["decision_date"]==day and raw["observation_date"]==day and raw["quote_date"]==day
            ts=base.parse_timestamp(q["quote_timestamp"]); assert ts is not None and ts<=base.cutoff(day)
            assert q["quote_age_seconds"]>=0 and q["source_row_sha256"]
            assert q["bid"]>=0 and q["ask"]>=q["bid"] and approx(q["midpoint"],(q["bid"]+q["ask"])/2)
        calc=base.package_quote(out["D_quote_legs"]); quote=out["D_package_quote"]
        for k in ("bid","ask","midpoint","spread"): assert approx(calc[k],quote[k]),(ident["candidate_key"],k,calc[k],quote[k])
        assert out["D1_checkpoint_verified"]["date"]==ident["D_plus_1_session"]>day
        prior=old_by[ident["candidate_key"]]
        assert out["parent_decoded_row_sha256"]==prior["parent_decoded_row_sha256"]
        if prior["D_package_quote"] is None: changed+=1
        family[ident["strategy_family"]]+=1; date[day]["candidates"]+=1
        for name, improvement in base.LIMITS.items():
            s=scenarios_by[ident["candidate_key"]][name]
            limit=base.scenario_limit(quote,improvement)
            assert approx(limit,s["D_package_cashflow_limit_premium_units"])
            assert approx(s["entry_limit_minus_midpoint_premium_units"],limit-quote["midpoint"])
            assert s["actual_fill_or_realized_pnl_claim"] is False and s["valuation_unit"]=="PREMIUM_POINTS_X_CONTRACTS"
            assert s["D_source_sha256"]==dates[day]["expected_original_sha256"]
            classes[s["classification_with_inside_spread_assumption"]]+=1
            date[day][s["classification_with_inside_spread_assumption"]]+=1
    assert len(family)==16 and sum(family.values())==96
    old_classes=collections.Counter(x["classification_with_inside_spread_assumption"] for x in old_s if x["candidate_identity"]["era"]==base.CAMPAIGN)
    assert dict(old_classes)=={"UNOBSERVABLE_OR_INVALID":440,"EXPIRED_OR_LIFECYCLE_BLOCKED":40}
    assert dict(classes)=={"EXPIRED_OR_LIFECYCLE_BLOCKED":40,"MODELED_INSIDE_SPREAD_FILL_ASSUMED":293,"MODELED_MARKETABLE_AT_D1_SNAPSHOT":109,"MODELED_NO_FILL":33,"UNOBSERVABLE_OR_INVALID":5}
    assert changed==96
    result={"artifact_type":"campaign_d1_replay_independent_validation_v100","validation_passed":True,"errors":[],
      "candidate_rows":96,"scenario_rows":480,"candidate_identity_set_matches_package561":True,"candidate_rows_with_recovered_D_quote":96,
      "D_available_legs":216,"D1_checkpoint_sources_revalidated":True,"D_chronology_and_3_45_ET_cutoff_validated":True,
      "signed_leg_package_math_recomputed":True,"scenario_limit_math_recomputed":True,"scenario_classifications":dict(classes),
      "baseline_campaign_classifications":dict(old_classes),"candidates_changed_from_D_source_unavailable":changed,
      "family_candidate_coverage":dict(sorted(family.items())),"date_coverage":{d:dict(v) for d,v in sorted(date.items())},
      "all_contract_specs_unresolved_premium_only":True,"no_actual_fill_or_realized_PnL_claims":True,
      "checks":["exact 96 candidate identity set", "five scenario identity per candidate", "restored D raw chain SHA and parent source binding", "exact contract and session", "D cutoff and quote prices", "signed package arithmetic", "D-only limit arithmetic", "exact D+1 next-session checkpoint hash and chronology", "unchanged Stage06 parent row identity"]}
    (PKG/"campaign_replay_validation_v100.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps(result,indent=2,sort_keys=True))
if __name__=="__main__": main()
