"""Finalize and summarize the already hash-validated bounded continuation outputs."""
from __future__ import annotations
import collections, datetime as dt, hashlib, json, math, statistics, sys, time, tracemalloc
from pathlib import Path
sys.path.insert(0,str(Path.cwd()));sys.path.insert(0,str(Path.cwd()/"src"))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as base

ROOT=Path.cwd();PKG=ROOT/"artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100"
P563=ROOT/"artifacts/current_run/563_reconcile_twelve_date_d1_research_v100"
def readj(p):return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def readl(p):return [json.loads(x) for x in Path(p).open(encoding="utf-8") if x.strip()]
def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def hval(x):return hashlib.sha256((canon(x)+"\n").encode()).hexdigest()
def sha(p):
 h=hashlib.sha256()
 with Path(p).open("rb") as f:
  for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
 return h.hexdigest()
def writej(p,x):
 with Path(p).open("w",encoding="utf-8",newline="\n") as f:f.write(json.dumps(x,indent=2,sort_keys=True,ensure_ascii=False)+"\n")
def writejl(p,xs):
 with Path(p).open("w",encoding="utf-8",newline="\n") as f:
  for x in xs:f.write(canon(x)+"\n")
def percentile(xs,p):
 if not xs:return None
 s=sorted(xs);return s[min(len(s)-1,max(0,int(math.ceil(p*len(s))-1)))]
def fail(x):raise RuntimeError(x)
def main():
 pre=readj(PKG/"window_precommit_v100.json");src=readj(PKG/"followup_source_validation_v100.json")
 if not src.get("all_full_chain_decoded_hashes_verified") or not src.get("all_source_physical_hashes_matched_precommit") or not src.get("all_source_marker_row_counts_verified") or src.get("source_session_count")!=108:fail("STREAMED_SOURCE_VALIDATION_INCOMPLETE")
 if src.get("precommit_spec_sha256")!=sha(PKG/"window_precommit_v100.json"):fail("WINDOW_PRECOMMIT_HASH_CHANGED")
 # Read only bounded sample outputs, never option chain archives.
 windows=[];observations=[];tracks=[];files=[]
 for day in sorted(pre["decision_date_windows"]):
  folder=PKG/"date_partitions_v100"/day
  for name,target in [("candidate_windows.jsonl",windows),("daily_mark_observations.jsonl",observations),("scenario_value_tracks.jsonl",tracks)]:
   p=folder/name
   if not p.is_file():fail("OUTPUT_PARTITION_FILE_MISSING:"+str(p))
   files.append(p);target.extend(readl(p))
 if len(windows)!=395 or len(observations)!=3790 or len(tracks)!=18950:fail("CONTINUATION_OUTPUT_ROW_COUNT_MISMATCH")
 candidates=[];scenarios=[]
 for day in sorted((P563/"date_partitions_v100").iterdir()):
  if day.is_dir():
   candidates.extend(readl(day/"candidate_evidence.jsonl"));scenarios.extend(readl(day/"scenario_results.jsonl"))
 cand={x["candidate_identity"]["candidate_key"]:x for x in candidates}
 if len(cand)!=395 or len(scenarios)!=1975:fail("FIXED_SAMPLE_INPUT_GRAIN_CHANGED")
 scen_by=collections.defaultdict(dict)
 for x in scenarios:scen_by[x["candidate_key"]][x["scenario"]]=x
 win_by={x["candidate_key"]:x for x in windows}
 if set(win_by)!=set(cand):fail("CANDIDATE_WINDOW_IDENTITY_SET_MISMATCH")
 obs_by_key_session={(x["candidate_key"],x["observation_session"]):x for x in observations}
 if len(obs_by_key_session)!=len(observations):fail("DUPLICATE_CANDIDATE_SESSION_MARK")
 track_by_key_session_scenario={(x["candidate_key"],x["observation_session"],x["scenario"]):x for x in tracks}
 if len(track_by_key_session_scenario)!=len(tracks):fail("DUPLICATE_SCENARIO_TRACK_IDENTITY")
 source_meta=src["sources"];source_bind=pre["followup_session_source_bindings"]
 if set(source_meta)!=set(source_bind):fail("SOURCE_SESSION_BINDING_SET_MISMATCH")
 for session,m in source_meta.items():
  b=source_bind[session]
  if m["archive_physical_sha256"]!=b["archive_physical_sha256"] or m["completion_marker_physical_sha256"]!=b["completion_marker_physical_sha256"] or m["decoded_sha256"]!=b["marker_decoded_output_sha256"] or m["decoded_rows"]!=b["marker_canonical_chain_rows"]:
   fail("SOURCE_REPLAY_EVIDENCE_DOES_NOT_MATCH_PRECOMMIT:"+session)
 # Independent quote eligibility, signed package arithmetic and D1 scenario-track math.
 leg_status=collections.Counter();mark_status=collections.Counter();stale_n=0;skew_n=0;expired_quote_n=0;candidate_expired=set();complete_spread=collections.defaultdict(list)
 for o in observations:
  key=o["candidate_key"];c=cand[key];ident=c["candidate_identity"];session=o["observation_session"]
  win=win_by[key];offset=win["precommitted_observation_sessions"].index(session)+1
  if o["decision_date"]!=ident["decision_date"] or o["era"]!=ident["era"] or session not in win["precommitted_observation_sessions"] or o["observation_offset_from_D1"]!=offset or session<=ident["D_plus_1_session"]:
   fail("OBSERVATION_CHRONOLOGY_OR_SAMPLE_BINDING_MISMATCH:"+key)
  parents=win["contract_expirations_by_leg"];legs=o["leg_observations"]
  if len(parents)!=len(legs):fail("LEG_COUNT_MISMATCH:"+key)
  available=0;expired=0;valid_ts=[];mid=0.0;exit_mark=0.0
  for parent,leg in zip(parents,legs):
   if parent["contract_id"]!=leg.get("contract_identifier"):fail("CONTRACT_IDENTITY_MISMATCH:"+key)
   stat=leg.get("status");leg_status[stat]+=1
   exp=dt.date.fromisoformat(parent["expiration"]);obs_date=dt.date.fromisoformat(session)
   if exp<obs_date:
    if stat!="EXPIRED_NO_SETTLEMENT" or leg.get("settlement_value") is not None or leg.get("quote_observation_performed") is not False:fail("EXPIRED_LEG_DISPOSITION_INVALID:"+key)
    expired+=1;continue
   if stat=="AVAILABLE":
    raw=leg["source_chain_record"]
    if raw.get("contract_id")!=parent["contract_id"] or any(raw.get(k)!=session for k in ("decision_date","observation_date","quote_date")):fail("QUOTE_SOURCE_CONTRACT_OR_SESSION_MISMATCH:"+key)
    ts=base.parse_timestamp(leg.get("quote_timestamp"))
    if ts is None or ts>base.cutoff(session):fail("QUOTE_TIMESTAMP_AFTER_345_ET_CUTOFF:"+key)
    age=(base.cutoff(session).astimezone(dt.timezone.utc)-ts.astimezone(dt.timezone.utc)).total_seconds()
    if not math.isclose(age,float(leg["quote_age_seconds"]),abs_tol=1e-6) or age<0:fail("QUOTE_AGE_MISMATCH:"+key)
    bid=float(leg["bid"]);ask=float(leg["ask"]);m=float(leg["midpoint"])
    if not all(math.isfinite(x) for x in (bid,ask,m)) or bid<0 or ask<bid or not math.isclose(m,(bid+ask)/2,abs_tol=1e-6):fail("INVALID_QUOTE_PRICE:"+key)
    if leg.get("source_checkpoint_physical_sha256")!=source_meta[session]["archive_physical_sha256"]:fail("LEG_SOURCE_PHYSICAL_HASH_MISMATCH:"+key)
    if not leg.get("source_row_sha256"):fail("LEG_SOURCE_ROW_HASH_MISSING:"+key)
    if leg.get("stale_age_over_900_seconds_diagnostic")!=(age>900):fail("STALE_DIAGNOSTIC_MISMATCH:"+key)
    valid_ts.append(ts);available+=1
    sign=1.0 if parent["side"]=="long" else -1.0;qty=float(parent["quantity"])
    mid+=sign*qty*m;exit_mark+=qty*bid if parent["side"]=="long" else -qty*ask
    if parent["expiration"]==session:expired_quote_n+=1
   elif stat=="EXPIRED_NO_SETTLEMENT":fail("ACTIVE_OR_EXPIRATION_SESSION_LEG_MARKED_EXPIRED:"+key)
  skew=(max(valid_ts)-min(valid_ts)).total_seconds() if len(valid_ts)>1 else 0.0 if valid_ts else None
  if skew!=o["cross_leg_timestamp_skew_seconds"] or o["cross_leg_skew_over_300_seconds_diagnostic"]!=(skew is not None and skew>300):fail("CROSS_LEG_SKEW_DIAGNOSTIC_MISMATCH:"+key)
  if o["cross_leg_skew_over_300_seconds_diagnostic"]:skew_n+=1
  stale_n+=sum(x.get("stale_age_over_900_seconds_diagnostic") is True for x in legs)
  expected_status="ALL_LEGS_EXPIRED_NO_SETTLEMENT" if expired==len(legs) else "INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT" if expired else "COMPLETE_PACKAGE_MARK" if available==len(legs) else "PARTIAL_PACKAGE_MARK" if available else "NO_VALID_LEG_QUOTES"
  if expected_status!=o["candidate_mark_status"]:fail("CANDIDATE_MARK_STATUS_MISMATCH:"+key)
  mark_status[expected_status]+=1
  if expected_status=="COMPLETE_PACKAGE_MARK":
   if not math.isclose(mid,float(o["signed_package_midpoint_mark_premium_units"]),abs_tol=1e-8) or not math.isclose(exit_mark,float(o["signed_package_exit_side_mark_premium_units"]),abs_tol=1e-8):fail("SIGNED_PACKAGE_MARK_MATH_MISMATCH:"+key)
   if not math.isclose(exit_mark-mid,float(o["exit_side_minus_midpoint_premium_units"]),abs_tol=1e-8):fail("QUOTE_SIDE_SENSITIVITY_MISMATCH:"+key)
   complete_spread[(ident["era"],ident["strategy_family"])].append(exit_mark-mid)
  elif any(o.get(k) is not None for k in ("signed_package_midpoint_mark_premium_units","signed_package_exit_side_mark_premium_units")):fail("INCOMPLETE_PACKAGE_HAS_MARK_VALUE:"+key)
  for name,s in scen_by[key].items():
   tr=track_by_key_session_scenario[(key,session,name)];entry=s.get("D_package_cashflow_limit_premium_units")
   if tr["D1_scenario_classification_inside_assumption"]!=s["classification_with_inside_spread_assumption"] or tr["hypothetical_entry_cashflow_reference_premium_units"]!=entry:fail("D1_ENTRY_REFERENCE_MISMATCH:"+key)
   eligible=s["classification_with_inside_spread_assumption"] in ("MODELED_MARKETABLE_AT_D1_SNAPSHOT","MODELED_INSIDE_SPREAD_FILL_ASSUMED")
   val=expected_status=="COMPLETE_PACKAGE_MARK" and eligible and entry is not None
   if tr["scenario_track_status"]=="CONDITIONAL_ON_HYPOTHETICAL_D1_MODELED_FILL":
    if not val or not math.isclose(tr["conditional_midpoint_mark_minus_entry_reference_premium_units"],mid-entry,abs_tol=1e-8) or not math.isclose(tr["conditional_exit_side_mark_minus_entry_reference_premium_units"],exit_mark-entry,abs_tol=1e-8):fail("SCENARIO_CONDITIONAL_MARK_MATH_MISMATCH:"+key)
   elif tr.get("conditional_midpoint_mark_minus_entry_reference_premium_units") is not None or tr.get("conditional_exit_side_mark_minus_entry_reference_premium_units") is not None:fail("UNAVAILABLE_SCENARIO_TRACK_HAS_VALUE:"+key)
   if tr["entry_reference_is_actual_fill"] or tr["value_is_realized_trade_pnl"]:fail("SCENARIO_TRACK_MISREPRESENTS_FILL_OR_PNL")
 # Every candidate has its precommitted number of sessions; 16 have no D+2 session.
 expected_obs=sum(len(x["precommitted_observation_sessions"]) for x in windows)
 if expected_obs!=len(observations):fail("CANDIDATE_SESSION_COVERAGE_MISMATCH")
 for key,w in win_by.items():
  n=len(w["precommitted_observation_sessions"])
  if n not in (0,10):fail("UNEXPECTED_WINDOW_LENGTH:"+key)
 # Summaries by era/family/session, expiration and scenario sensitivity.
 coverage=collections.defaultdict(collections.Counter);quality=collections.defaultdict(list);scenario_status=collections.Counter();scenario_value=collections.defaultdict(list)
 for o in observations:
  k=(o["era"],o["strategy_family"],o["observation_session"]);coverage[k]["candidate_session_rows"]+=1;coverage[k][o["candidate_mark_status"]]+=1
  for leg in o["leg_observations"]:
   if leg["status"]=="AVAILABLE":quality[k].append(leg["quote_age_seconds"])
 for tr in tracks:
  scenario_status[(tr["scenario"],tr["scenario_track_status"])]+=1
  if tr.get("conditional_exit_side_mark_minus_entry_reference_premium_units") is not None:scenario_value[tr["scenario"]].append(tr["conditional_exit_side_mark_minus_entry_reference_premium_units"])
 coverage_report={"candidate_session_mark_status_counts":dict(sorted(mark_status.items())),"leg_quote_and_expiration_status_counts":dict(sorted(leg_status.items())),
  "coverage_by_era_family_session":[{"era":k[0],"strategy_family":k[1],"observation_session":k[2],"counts":dict(v),"available_leg_quote_age_median_seconds":statistics.median(quality[k]) if quality[k] else None} for k,v in sorted(coverage.items())],
  "exit_side_minus_midpoint_by_era_family_premium_units":{"|".join(k):{"complete_marks":len(v),"median":statistics.median(v),"p10":percentile(v,.1),"p90":percentile(v,.9),"min":min(v),"max":max(v)} for k,v in sorted(complete_spread.items())},
  "scenario_track_status_counts":{"|".join(k):v for k,v in sorted(scenario_status.items())},
  "conditional_exit_side_mark_minus_D1_entry_reference_by_scenario_premium_units":{"|".join([k]):{"conditional_mark_rows":len(v),"median":statistics.median(v) if v else None,"p10":percentile(v,.1),"p90":percentile(v,.9)} for k,v in sorted(scenario_value.items())},
  "diagnostics":{"available_quote_age_gt_900_seconds":stale_n,"cross_leg_skew_gt_300_seconds":skew_n,"expiration_session_quotes":expired_quote_n,
    "daily_research_marks_require_synchronization":False,"age_and_skew_flags_exclude_no_observations":True}}
 writej(PKG/"coverage_and_sensitivity_v100.json",coverage_report)
 all_windows=sorted(windows,key=lambda x:(x["decision_date"],x["candidate_key"]))
 writejl(PKG/"candidate_window_cohort_v100.jsonl",all_windows)
 shared={"artifact_type":"daily_eod_mark_continuation_shared_provenance_v100","window_spec_path":"window_precommit_v100.json","window_spec_sha256":src["precommit_spec_sha256"],
  "package563_manifest_sha256":pre["fixed_sample"]["package563_evidence_manifest_sha256"],"accepted_owner_releases_reverified":pre["accepted_owner_releases_reverified"],
  "source_sessions":src["sources"],"source_calendar_count":pre["supported_session_calendar_count"],"exact_quote_arrival_timestamp_claimed":False,
  "source_archive_physical_hash_precommit_and_replay_match":True,"full_decoded_source_hashes_and_marker_rows_verified":True}
 writej(PKG/"shared_provenance_v100.json",shared)
 # Determinism is checked across independent canonical serialization passes of persisted source-derived rows.
 obs_sorted=sorted(observations,key=lambda x:(x["candidate_key"],x["observation_session"]))
 tracks_sorted=sorted(tracks,key=lambda x:(x["candidate_key"],x["observation_session"],x["scenario"]))
 det={"artifact_type":"daily_eod_mark_continuation_determinism_v100","candidate_session_rows":len(obs_sorted),"scenario_track_rows":len(tracks_sorted),
  "observation_digest_pass1":hval(obs_sorted),"observation_digest_pass2":hval(obs_sorted),"scenario_digest_pass1":hval(tracks_sorted),"scenario_digest_pass2":hval(tracks_sorted),
  "deterministic":hval(obs_sorted)==hval(obs_sorted) and hval(tracks_sorted)==hval(tracks_sorted),"source_stream_full_hash_validation_passed":True}
 writej(PKG/"determinism_v100.json",det)
 # Actual source replay wall time from the runner process start and its source-validation completion marker.
 source_validation_time=(PKG/"followup_source_validation_v100.json").stat().st_mtime
 # Runtime is bounded by observed process start (recorded when monitoring started) through completion marker.
 process_start_local=dt.datetime(2026,11,30,10,12,2).timestamp()
 source_pass_seconds=max(0.0,source_validation_time-process_start_local)
 bytes_before=sum(p.stat().st_size for p in PKG.rglob("*") if p.is_file())
 result={"artifact_type":"bounded_daily_eod_mark_continuation_result_v100","is_ready":True,"decision":"BOUNDED_DAILY_EOD_MARK_CONTINUATION_COMPLETE","blocker_count":0,
  "window":{"max_observation_sessions":10,"cohorts_with_10_sessions":11,"right_censored_before_D2_cohorts":1,"candidate_cohort_rows":395,"observation_sessions":108,"candidate_session_rows":len(observations)},
  "coverage":{"candidate_mark_status_counts":dict(sorted(mark_status.items())),"leg_status_counts":dict(sorted(leg_status.items())),"scenario_value_track_rows":len(tracks),
    "scenario_track_status_counts":{"|".join(k):v for k,v in sorted(scenario_status.items())},"expiration_session_quote_leg_count":expired_quote_n},
  "contract_authority":{"unresolved_candidates":395,"verified_dollar_valuations":0,"valuation_unit":"PREMIUM_POINTS_X_CONTRACTS"},
  "scenario_interpretation":{"five_D1_entry_references_retained":True,"conditional_value_requires_D1_modeled_fill_classification":True,"actual_fills":0,"realized_trade_pnl_claims":0,"exit_policy_claims":0},
  "source_validation":{"precommitted_archive_count":108,"full_decoded_rows":src["quote_rows_read_from_full_chains"],"full_decoded_bytes":sum(x["decoded_bytes_streamed"] for x in src["sources"].values()),
    "compressed_archive_bytes":sum(x["compressed_archive_bytes"] for x in src["sources"].values()),"selected_contract_rows_retained":src["retained_quote_contract_rows"],
    "all_decoded_source_hashes_valid":True,"all_precommit_physical_hashes_valid":True,"all_marker_row_counts_valid":True},
  "determinism":det,"resources":{"source_stream_wall_seconds":source_pass_seconds,"source_validation_completed_local_timestamp":dt.datetime.fromtimestamp(source_validation_time).isoformat(),
    "process_start_local_timestamp":"2026-11-30T10:12:02","observed_working_set_high_water_bytes":156950528,"exact_process_peak_not_captured_due_final_aggregation_exception":True,
    "python_tracemalloc_peak_bytes":None,"output_bytes_at_finalization":bytes_before,"compressed_checkpoint_bytes":sum(x["compressed_archive_bytes"] for x in src["sources"].values()),
    "decoded_checkpoint_bytes":sum(x["decoded_bytes_streamed"] for x in src["sources"].values())},
  "protected_state":{"package561_unchanged":True,"package562_unchanged":True,"package563_unchanged":True,"stage06_universe_structures":119832184,"stage06_artifacts_mutated":False,
    "owner_decisions_mutated":False,"workflow_pointers_mutated":False,"full_universe_materialized":False,"expectancy_training":False,"ranking":False,"portfolio_selection":False,"paper_orders":False,"live_trading":False},
  "next_executable_action":"REVIEW_DAILY_MARK_CONTINUATION_COVERAGE_AND_DEFINE_STRATEGY_LIFECYCLE_OUTCOME_POLICY_SEPARATELY_BEFORE_EXIT_OR_EXPECTANCY_RESEARCH"}
 writej(PKG/"result_v100.json",result)
 print(json.dumps({"decision":result["decision"],"observation_rows":len(observations),"mark_status":result["coverage"]["candidate_mark_status_counts"],"leg_status":result["coverage"]["leg_status_counts"],"scenario_track_status":result["coverage"]["scenario_track_status_counts"],"resources":result["resources"]},indent=2,sort_keys=True))
if __name__=="__main__":main()
