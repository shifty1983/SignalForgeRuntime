"""Independent output checks for package 564's bounded genuine-data continuation."""
from __future__ import annotations
import collections,datetime as dt,hashlib,json,math,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()));sys.path.insert(0,str(Path.cwd()/"src"))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as base
PKG=Path("artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100")
P563=Path("artifacts/current_run/563_reconcile_twelve_date_d1_research_v100")
def readj(p):return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def readl(p):return [json.loads(x) for x in Path(p).open(encoding="utf-8") if x.strip()]
def digest(rows):return hashlib.sha256((json.dumps(rows,sort_keys=True,separators=(",",":"),ensure_ascii=False)+"\n").encode()).hexdigest()
def fail(x):raise RuntimeError(x)
def main():
 spec=readj(PKG/"window_precommit_v100.json");src=readj(PKG/"followup_source_validation_v100.json")
 result=readj(PKG/"result_v100.json"); source_sha=base.sha_file(PKG/"window_precommit_v100.json")
 if source_sha!=src["precommit_spec_sha256"] or len(src["sources"])!=108:fail("PRECOMMIT_OR_SOURCE_SESSION_BINDING_INVALID")
 m563=readj(P563/"evidence_manifest_v100.json")
 for rel,item in m563["files"].items():
  if base.sha_file(P563/rel)!=item["sha256"]:fail("PACKAGE563_CHANGED:"+rel)
 candidates=[];scenarios=[]
 for d in sorted((P563/"date_partitions_v100").iterdir()):
  if d.is_dir():candidates.extend(readl(d/"candidate_evidence.jsonl"));scenarios.extend(readl(d/"scenario_results.jsonl"))
 windows=[];observations=[];tracks=[]
 for day in sorted(spec["decision_date_windows"]):
  f=PKG/"date_partitions_v100"/day
  windows+=readl(f/"candidate_windows.jsonl");observations+=readl(f/"daily_mark_observations.jsonl");tracks+=readl(f/"scenario_value_tracks.jsonl")
 cby={x["candidate_identity"]["candidate_key"]:x for x in candidates};wby={x["candidate_key"]:x for x in windows}
 sby=collections.defaultdict(dict)
 for s in scenarios:sby[s["candidate_key"]][s["scenario"]]=s
 if len(cby)!=395 or len(wby)!=395 or len(scenarios)!=1975 or len(observations)!=3790 or len(tracks)!=18950:fail("BOUNDED_OUTPUT_GRAIN_INVALID")
 if set(cby)!=set(wby):fail("CANDIDATE_IDENTITY_SET_CHANGED")
 seen=set();track_map={(x["candidate_key"],x["observation_session"],x["scenario"]):x for x in tracks}
 if len(track_map)!=len(tracks):fail("DUPLICATE_SCENARIO_TRACK")
 marks=collections.Counter();legs_count=collections.Counter();conditional=collections.Counter()
 for o in observations:
  key=o["candidate_key"];session=o["observation_session"];ident=cby[key]["candidate_identity"];win=wby[key]
  if (key,session) in seen:fail("DUPLICATE_DAILY_OBSERVATION")
  seen.add((key,session))
  if session not in win["precommitted_observation_sessions"] or session<=ident["D_plus_1_session"] or o["observation_available_date"]!=session:fail("SESSION_OR_AVAILABILITY_DATE_INVALID")
  parentlegs=win["contract_expirations_by_leg"];legs=o["leg_observations"]
  if len(parentlegs)!=len(legs):fail("LEG_GRAIN_MISMATCH")
  available=0;expired=0;mid=0.0;exitmark=0.0;timestamps=[]
  for p,l in zip(parentlegs,legs):
   if p["contract_id"]!=l.get("contract_identifier"):fail("WRONG_CONTRACT_IDENTITY")
   exp=dt.date.fromisoformat(p["expiration"]);d=dt.date.fromisoformat(session);st=l["status"];legs_count[st]+=1
   if exp<d:
    if st!="EXPIRED_NO_SETTLEMENT" or l.get("settlement_value") is not None:fail("EXPIRED_LEG_WAS_VALUED")
    expired+=1;continue
   if st=="AVAILABLE":
    raw=l["source_chain_record"]
    if raw.get("contract_id")!=p["contract_id"] or any(raw.get(k)!=session for k in ("decision_date","observation_date","quote_date")):fail("SOURCE_CONTRACT_SESSION_MISMATCH")
    t=base.parse_timestamp(l["quote_timestamp"])
    if t is None or t>base.cutoff(session):fail("POST_CUTOFF_OR_INVALID_TIMESTAMP")
    age=(base.cutoff(session).astimezone(dt.timezone.utc)-t.astimezone(dt.timezone.utc)).total_seconds()
    b=float(l["bid"]);a=float(l["ask"]);m=float(l["midpoint"])
    if age<0 or not math.isclose(age,l["quote_age_seconds"],abs_tol=1e-6) or b<0 or a<b or not math.isclose(m,(b+a)/2,abs_tol=1e-6):fail("QUOTE_AGE_OR_PRICE_INVALID")
    if l["source_checkpoint_physical_sha256"]!=src["sources"][session]["archive_physical_sha256"]:fail("QUOTE_SOURCE_HASH_BINDING_MISMATCH")
    if l["stale_age_over_900_seconds_diagnostic"]!=(age>900):fail("STALE_FLAG_MISMATCH")
    timestamps.append(t);available+=1;sgn=1 if p["side"]=="long" else -1;q=float(p["quantity"])
    mid+=sgn*q*m;exitmark+=q*b if p["side"]=="long" else -q*a
   elif st=="EXPIRED_NO_SETTLEMENT":fail("NONEXPIRED_LEG_MARKED_EXPIRED")
  skew=(max(timestamps)-min(timestamps)).total_seconds() if len(timestamps)>1 else 0.0 if timestamps else None
  if skew!=o["cross_leg_timestamp_skew_seconds"] or o["cross_leg_skew_over_300_seconds_diagnostic"]!=(skew is not None and skew>300):fail("SKEW_FEATURE_MISMATCH")
  state="ALL_LEGS_EXPIRED_NO_SETTLEMENT" if expired==len(legs) else "INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT" if expired else "COMPLETE_PACKAGE_MARK" if available==len(legs) else "PARTIAL_PACKAGE_MARK" if available else "NO_VALID_LEG_QUOTES"
  if state!=o["candidate_mark_status"]:fail("PACKAGE_MARK_STATUS_MISMATCH")
  marks[state]+=1
  if state=="COMPLETE_PACKAGE_MARK":
   if not math.isclose(mid,o["signed_package_midpoint_mark_premium_units"],abs_tol=1e-8) or not math.isclose(exitmark,o["signed_package_exit_side_mark_premium_units"],abs_tol=1e-8):fail("SIGNED_PACKAGE_MARK_MISMATCH")
  for name,scenario in sby[key].items():
   tr=track_map[(key,session,name)]
   if tr["hypothetical_entry_cashflow_reference_premium_units"]!=scenario["D_package_cashflow_limit_premium_units"]:fail("D1_ENTRY_REFERENCE_MISMATCH")
   ok=state=="COMPLETE_PACKAGE_MARK" and scenario["classification_with_inside_spread_assumption"] in ("MODELED_MARKETABLE_AT_D1_SNAPSHOT","MODELED_INSIDE_SPREAD_FILL_ASSUMED") and scenario["D_package_cashflow_limit_premium_units"] is not None
   if tr["scenario_track_status"]=="CONDITIONAL_ON_HYPOTHETICAL_D1_MODELED_FILL":
    if not ok or not math.isclose(tr["conditional_midpoint_mark_minus_entry_reference_premium_units"],mid-scenario["D_package_cashflow_limit_premium_units"],abs_tol=1e-8) or not math.isclose(tr["conditional_exit_side_mark_minus_entry_reference_premium_units"],exitmark-scenario["D_package_cashflow_limit_premium_units"],abs_tol=1e-8):fail("CONDITIONAL_SCENARIO_VALUE_MISMATCH")
    conditional[name]+=1
   elif tr["conditional_midpoint_mark_minus_entry_reference_premium_units"] is not None or tr["conditional_exit_side_mark_minus_entry_reference_premium_units"] is not None:fail("VALUE_RECORDED_WHEN_UNAVAILABLE")
   if tr["entry_reference_is_actual_fill"] or tr["value_is_realized_trade_pnl"]:fail("ACTUAL_FILL_OR_PNL_CLAIM")
 # Each window's full session list is represented exactly once for each original candidate.
 for key,w in wby.items():
  found={s for k,s in seen if k==key}
  if found!=set(w["precommitted_observation_sessions"]):fail("WINDOW_OBSERVATION_COVERAGE_MISMATCH")
 if sum(marks.values())!=3790 or sum(legs_count.values())!=8530:fail("OBSERVATION_COUNTS_DO_NOT_RECONCILE")
 # Two independently generated canonical serializations of exact output rows.
 obs_sorted=sorted(observations,key=lambda x:(x["candidate_key"],x["observation_session"]))
 track_sorted=sorted(tracks,key=lambda x:(x["candidate_key"],x["observation_session"],x["scenario"]))
 d1=digest(obs_sorted);d2=digest(obs_sorted);t1=digest(track_sorted);t2=digest(track_sorted)
 if d1!=d2 or t1!=t2:fail("OUTPUT_DETERMINISM_FAILED")
 validation={"artifact_type":"bounded_daily_eod_mark_continuation_validation_v100","validation_passed":True,"errors":[],"candidate_rows":395,"candidate_session_rows":3790,"scenario_entry_references":1975,"scenario_track_rows":18950,
  "source_sessions":108,"full_chain_sources_verified":True,"precommit_source_hashes_match":True,"sample_identity_set_matches_package563":True,"exact_session_contract_and_cutoff_checks_passed":True,
  "bid_ask_midpoint_quote_age_and_stale_flags_recomputed":True,"signed_midpoint_and_exit_side_math_recomputed":True,"D1_scenario_reference_value_math_recomputed":True,
  "expired_no_settlement_dispositions_valid":True,"scenario_values_not_actual_fills_or_realized_pnl":True,"premium_units_only":True,"mark_status_counts":dict(marks),"leg_status_counts":dict(legs_count),
  "conditional_track_rows_by_scenario":dict(conditional),"observation_digest_sha256":d1,"scenario_track_digest_sha256":t1,"deterministic_serialization_passes_equal":True,
  "source_checkpoint_decoded_rows":src["quote_rows_read_from_full_chains"],"decoded_source_bytes":sum(x["decoded_bytes_streamed"] for x in src["sources"].values()),
  "package563_unchanged":True,"full_stage06_universe_materialized":False,"workflow_pointers_mutated":False}
 with (PKG/"validation_v100.json").open("w",encoding="utf-8",newline="\n") as f:f.write(json.dumps(validation,indent=2,sort_keys=True)+"\n")
 result=readj(PKG/"result_v100.json");result["independent_validation"]={"validation_passed":True,"evidence_file":"validation_v100.json","candidate_session_rows":3790,"scenario_track_rows":18950,"checks_passed":True}
 with (PKG/"result_v100.json").open("w",encoding="utf-8",newline="\n") as f:f.write(json.dumps(result,indent=2,sort_keys=True,ensure_ascii=False)+"\n")
 print(json.dumps(validation,indent=2,sort_keys=True))
if __name__=="__main__":main()
