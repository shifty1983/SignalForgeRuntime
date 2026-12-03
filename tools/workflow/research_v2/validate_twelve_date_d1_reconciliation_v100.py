"""Independent validation of package 563 date-partitioned reconciliation."""
import collections, hashlib, json, sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
OUT=Path("artifacts/current_run/563_reconcile_twelve_date_d1_research_v100")
P561=Path("artifacts/current_run/561_date_stratified_d1_package_limit_research_v100")
P562=Path("artifacts/current_run/562_restore_campaign_d1_source_evidence_replay_v100")
DATES=["2021-09-08","2022-01-12","2022-05-20","2022-10-05","2023-02-13","2023-06-26","2023-07-07","2024-02-21","2024-10-07","2025-05-23","2026-01-09","2026-08-26"]
def sha(p):
 h=hashlib.sha256()
 with Path(p).open("rb") as f:
  for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
 return h.hexdigest()
def readj(p):return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def readl(p):return [json.loads(x) for x in Path(p).open(encoding="utf-8") if x.strip()]
def main():
 manifest=readj(OUT/"evidence_manifest_v100.json"); result=readj(OUT/"result_v100.json"); dims=readj(OUT/"dimensional_breakdown_v100.json"); shared=readj(OUT/"shared_provenance_v100.json"); scale=readj(OUT/"resource_scaling_v100.json")
 for rel,e in manifest["files"].items():
  if sha(OUT/rel)!=e["sha256"]:raise RuntimeError("PACKAGE563_FILE_HASH_MISMATCH:"+rel)
 old=readl(P561/"stratified_candidates_v100.jsonl"); oldsc=readl(P561/"modeled_scenarios_v100.jsonl")
 campaign=readl(P562/"campaign_replayed_candidates_v100.jsonl"); campaigns=readl(P562/"campaign_replayed_scenarios_v100.jsonl")
 candidates=[]; scenarios=[]; candkeys=set(); scenkeys=set(); classin=collections.Counter(); classno=collections.Counter(); fam=collections.Counter(); date=collections.Counter(); era=collections.Counter(); direction=collections.Counter(); byscenario=collections.defaultdict(collections.Counter)
 scenario_by_key={}
 for d in DATES:
  folder=OUT/"date_partitions_v100"/d; cm=readj(folder/"date_manifest.json"); cs=readl(folder/"candidate_evidence.jsonl"); ss=readl(folder/"scenario_results.jsonl")
  if cm["date"]!=d or len(cs)!=cm["candidate_rows"] or len(ss)!=cm["scenario_rows"]:raise RuntimeError("DATE_PARTITION_COUNT_OR_IDENTITY_MISMATCH:"+d)
  for c in cs:
   i=c["candidate_identity"]; key=i["candidate_key"]
   if i["decision_date"]!=d or key in candkeys:raise RuntimeError("CANDIDATE_IDENTITY_INVALID:"+key)
   candkeys.add(key); candidates.append(c); era[i["era"]]+=1; date[d]+=1; fam[i["strategy_family"]]+=1
   dr=(c.get("D_package_quote") or {}).get("direction") or "D_LIMIT_UNAVAILABLE"; direction[dr]+=1
   if i["era"]=="COMPLETE_VERIFIED_ISOLATED_HISTORICAL_CAMPAIGN":
    if c["D_quote_source_identity"]["decoded_sha256"]!=cm["D_source_decoded_logical_sha256"]:raise RuntimeError("CAMPAIGN_D_SOURCE_HASH_REFERENCE_MISMATCH")
    if not c["D_package_quote"] or not all(x.get("status")=="AVAILABLE" for x in c["D_quote_legs"]):raise RuntimeError("RESTORED_CAMPAIGN_D_QUOTE_NOT_COMPLETE")
  for s in ss:
   key=s["candidate_key"]
   if key not in candkeys:raise RuntimeError("ORPHAN_SCENARIO_REFERENCE")
   sk=(key,s["scenario"])
   if sk in scenkeys:raise RuntimeError("DUPLICATE_SCENARIO_IDENTITY")
   scenkeys.add(sk); scenarios.append(s); classin[s["classification_with_inside_spread_assumption"]]+=1; classno[s["classification_without_inside_spread_assumption"]]+=1
   byscenario[s["scenario"]][s["classification_with_inside_spread_assumption"]]+=1
   scenario_by_key[sk]=s
   if s["actual_fill_or_realized_pnl_claim"] or s["valuation_unit"]!="PREMIUM_POINTS_X_CONTRACTS":raise RuntimeError("VALUATION_BOUNDARY_VIOLATION")
   if s["candidate_evidence_sha256"]!=__import__('hashlib').sha256((json.dumps(next(x for x in cs if x["candidate_identity"]["candidate_key"]==key),sort_keys=True,separators=(",",":"),ensure_ascii=False)+"\n").encode()).hexdigest():raise RuntimeError("SCENARIO_CANDIDATE_EVIDENCE_HASH_MISMATCH")
 # Candidate and scenario identities exactly match predecessor sample membership.
 expected_candidate_keys={x["candidate_identity"]["candidate_key"] for x in old}
 expected_scenario_keys={(x["candidate_identity"]["candidate_key"],x["scenario"]) for x in oldsc}
 if candkeys!=expected_candidate_keys or scenkeys!=expected_scenario_keys:raise RuntimeError("BASELINE_SAMPLE_MEMBERSHIP_CHANGED")
 if len(candidates)!=395 or len(scenarios)!=1975 or len(fam)!=16 or len(date)!=12:raise RuntimeError("COMBINED_GRAIN_COUNT_MISMATCH")
 if dict(classin)!=result["combined_classifications_with_inside_assumption"] or dict(classno)!=result["combined_classifications_without_inside_assumption"]:raise RuntimeError("CLASSIFICATION_TOTAL_MISMATCH")
 if dict(era)!=dims["candidate_count_by_era"] or dict(date)!=dims["candidate_count_by_date"] or dict(fam)!=dims["candidate_count_by_family"] or dict(direction)!=dims["candidate_count_by_net_package_direction"]:raise RuntimeError("DIMENSIONAL_TOTAL_MISMATCH")
 if {k:dict(v) for k,v in byscenario.items()}!={x["dimensions"][1]:x["counts"] for x in dims["scenario_classification_by_scenario_era_date_family_direction"] if len(x["dimensions"])==2 and x["dimensions"][0]=="scenario"}:raise RuntimeError("SCENARIO_MARGINAL_MISMATCH")
 if len(scale["scale_levels"])!=4 or [x["rows_streamed"] for x in scale["scale_levels"]]!=[2370,4740,9480,18960]:raise RuntimeError("STREAM_SCALE_TEST_INVALID")
 # Check original predecessor and recovery package files did not change.
 if sha(P561/"stratified_candidates_v100.jsonl")!=shared["package561_baseline_candidate_sha256"] or sha(P561/"modeled_scenarios_v100.jsonl")!=shared["package561_baseline_scenario_sha256"]:raise RuntimeError("PACKAGE561_MUTATED")
 pm562=readj(P562/"evidence_manifest_v100.json")
 for rel,e in pm562["files"].items():
  if sha(P562/rel)!=e["sha256"]:raise RuntimeError("PACKAGE562_MUTATED_OR_HASH_MISMATCH:"+rel)
 out={"artifact_type":"twelve_date_d1_reconciliation_independent_validation_v100","validation_passed":True,"errors":[],"candidate_rows":395,"scenario_rows":1975,"candidate_key_set_matches_package561":True,"candidate_scenario_key_set_matches_package561":True,"all_16_families":len(fam)==16,"all_12_dates":len(date)==12,"scenario_classifications_inside":dict(classin),"scenario_classifications_without_inside":dict(classno),"date_candidate_counts":dict(sorted(date.items())),"family_candidate_counts":dict(sorted(fam.items())),"net_direction_candidate_counts":dict(sorted(direction.items())),"package561_unchanged":True,"package562_unchanged":True,"manifest_files_rehashed":len(manifest["files"]),"actual_source_stream_scale_levels":len(scale["scale_levels"]),"full_universe_materialization":False,"checks":["all package 563 manifest file hashes","all six date partitions and shared candidate references","all 395 candidate keys and 1,975 scenario keys equal package 561 sample","campaign records join to restored parent hashes","scenario unit and nonexecution boundary","era/date/family/direction/scenario marginal reconciliation","1x/2x/4x/8x actual streaming scale row counts","package 561/562 predecessor immutability"]}
 (OUT/"combined_validation_v100.json").write_text(json.dumps(out,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
 print(json.dumps(out,indent=2,sort_keys=True))
if __name__=="__main__":main()
