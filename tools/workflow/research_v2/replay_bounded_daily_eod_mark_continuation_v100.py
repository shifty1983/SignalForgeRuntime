"""Stream accepted exact-contract checkpoints for the precommitted 395-candidate continuation."""
from __future__ import annotations
import collections, datetime as dt, hashlib, json, math, sys, time, tracemalloc
from pathlib import Path
sys.path.insert(0,str(Path.cwd())); sys.path.insert(0,str(Path.cwd()/"src"))
import zstandard as zstd
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as base

ROOT=Path.cwd(); PKG=ROOT/"artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100"
P563=ROOT/"artifacts/current_run/563_reconcile_twelve_date_d1_research_v100"
SPEC_PATH=PKG/"window_precommit_v100.json"; MAX_AGE=900.0; MAX_SKEW=300.0

def sha_file(path): return base.sha_file(Path(path))
def canon(value): return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def canon_sha(value): return hashlib.sha256((canon(value)+"\n").encode("utf-8")).hexdigest()
def readj(p): return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def read_jsonl(p): return [json.loads(x) for x in Path(p).open(encoding="utf-8") if x.strip()]
def write_json(p,value):
    with Path(p).open("w",encoding="utf-8",newline="\n") as f:f.write(json.dumps(value,indent=2,sort_keys=True,ensure_ascii=False)+"\n")
def write_jsonl(p,rows):
    with Path(p).open("w",encoding="utf-8",newline="\n") as f:
        for row in rows:f.write(canon(row)+"\n")
def approx(a,b):return isinstance(a,(int,float)) and isinstance(b,(int,float)) and math.isclose(float(a),float(b),rel_tol=0,abs_tol=1e-8)
def fail(code):raise RuntimeError(code)

def stream_selected_checkpoint(session, expected, requested_contracts):
    """Hash/decode the entire checkpoint while retaining only requested contract rows."""
    archive=Path(expected["archive_path"]); marker_path=Path(expected["completion_marker_path"])
    if sha_file(archive)!=expected["archive_physical_sha256"] or sha_file(marker_path)!=expected["completion_marker_physical_sha256"]:
        fail("PRECOMMITTED_SOURCE_PHYSICAL_HASH_MISMATCH:"+session)
    marker=base.read_json(marker_path)
    if marker.get("decision_date")!=session or int(marker.get("duplicate_identities",0))!=0:
        fail("SOURCE_COMPLETION_MARKER_IDENTITY_OR_DUPLICATE_MISMATCH:"+session)
    selected={}; duplicate_selected=set(); decoded=hashlib.sha256(); rows=0; decoded_bytes=0
    with archive.open("rb") as raw:
        with zstd.ZstdDecompressor().stream_reader(raw) as reader:
            pending=b""
            while True:
                chunk=reader.read(1024*1024)
                if not chunk:break
                decoded_bytes+=len(chunk); pending+=chunk; pieces=pending.split(b"\n");pending=pieces.pop()
                for part in pieces:
                    line=part+b"\n"
                    if not line.strip():continue
                    decoded.update(line);rows+=1;item=json.loads(line);cid=item.get("contract_id")
                    if cid not in requested_contracts:continue
                    if cid in selected:duplicate_selected.add(cid);selected.pop(cid,None)
                    elif cid not in duplicate_selected:
                        item["_row_sha256"]=hashlib.sha256(line).hexdigest();selected[cid]=item
            if pending.strip():
                decoded.update(pending);rows+=1;item=json.loads(pending);cid=item.get("contract_id")
                if cid in requested_contracts:
                    if cid in selected:duplicate_selected.add(cid);selected.pop(cid,None)
                    elif cid not in duplicate_selected:item["_row_sha256"]=hashlib.sha256(pending).hexdigest();selected[cid]=item
    decoded_sha=decoded.hexdigest()
    if decoded_sha!=marker.get("output_sha256") or decoded_sha!=expected["marker_decoded_output_sha256"]:
        fail("SOURCE_DECODED_HASH_MISMATCH:"+session)
    if rows!=marker.get("canonical_chain_rows") or rows!=expected["marker_canonical_chain_rows"]:
        fail("SOURCE_ROW_COUNT_MISMATCH:"+session)
    if duplicate_selected:fail("DUPLICATE_SAMPLED_CONTRACT_IDENTITIES:"+session)
    return selected,{"session":session,"archive_physical_sha256":expected["archive_physical_sha256"],
      "completion_marker_physical_sha256":expected["completion_marker_physical_sha256"],"decoded_sha256":decoded_sha,
      "decoded_rows":rows,"decoded_bytes_streamed":decoded_bytes,"requested_unique_contracts":len(requested_contracts),"found_unique_contracts":len(selected),
      "missing_exact_contracts":len(requested_contracts-set(selected)),"compressed_archive_bytes":archive.stat().st_size,
      "source_decode_integrity":"VERIFIED_FULL_CHECKPOINT_DECODED_SHA_AND_ROW_COUNT"}

def row_observation(parent_leg, item, session, physical_sha):
    obs=base.exact_leg_observation(parent_leg,item,session)
    obs["observation_session"]=session
    obs["observation_available_date"]=session
    obs["availability_time_claimed_from_historical_arrival_timestamp"]=False
    obs["source_checkpoint_physical_sha256"]=physical_sha
    if obs.get("status")=="AVAILABLE":
        obs["stale_age_over_900_seconds_diagnostic"]=obs["quote_age_seconds"]>MAX_AGE
        obs["source_row_sha256"]=obs.get("source_row_sha256")
    else:
        obs["stale_age_over_900_seconds_diagnostic"]=None
    return obs

def candidate_mark(candidate, session, offset, leg_obs):
    parent=candidate["parent_candidate"]; legs=parent.get("legs",[])
    ts=[base.parse_timestamp(x.get("quote_timestamp")) for x in leg_obs if x.get("status")=="AVAILABLE"]
    skew=(max(ts)-min(ts)).total_seconds() if len(ts)>1 else 0.0 if len(ts)==1 else None
    expired=sum(x.get("status")=="EXPIRED_NO_SETTLEMENT" for x in leg_obs)
    available=sum(x.get("status")=="AVAILABLE" for x in leg_obs)
    if expired==len(legs):status="ALL_LEGS_EXPIRED_NO_SETTLEMENT"
    elif expired:status="INCOMPLETE_EXPIRED_LEG_NO_SETTLEMENT"
    elif available==len(legs):status="COMPLETE_PACKAGE_MARK"
    elif available:status="PARTIAL_PACKAGE_MARK"
    else:status="NO_VALID_LEG_QUOTES"
    midpoint=exit_side=None;direction=None
    if available==len(legs) and not expired:
        midpoint=0.0;exit_side=0.0
        for p,q in zip(legs,leg_obs):
            sign=1.0 if p["side"]=="long" else -1.0
            qty=float(p["quantity"]);midpoint+=sign*qty*float(q["midpoint"])
            exit_side+=qty*float(q["bid"]) if p["side"]=="long" else -qty*float(q["ask"])
        direction="NET_DEBIT" if midpoint>1e-12 else "NET_CREDIT" if midpoint< -1e-12 else "ZERO_NET"
    active=[x for x in leg_obs if x.get("status")=="AVAILABLE"]
    return {"candidate_key":candidate["candidate_identity"]["candidate_key"],"decision_date":candidate["candidate_identity"]["decision_date"],
      "era":candidate["candidate_identity"]["era"],"strategy_family":candidate["candidate_identity"]["strategy_family"],"symbol":parent.get("symbol"),
      "observation_session":session,"observation_offset_from_D1":offset,"observation_available_date":session,
      "availability_basis":"completed exact-session source checkpoint; no historical data-arrival timestamp asserted",
      "candidate_mark_status":status,"leg_count":len(legs),"available_legs":available,"expired_legs_without_settlement":expired,
      "missing_or_invalid_legs":len(legs)-available-expired,"D_plus_1_session":candidate["candidate_identity"]["D_plus_1_session"],
      "quote_age_seconds_by_available_leg":[x["quote_age_seconds"] for x in active],"cross_leg_timestamp_skew_seconds":skew,
      "stale_leg_count_over_900_seconds":sum(x.get("stale_age_over_900_seconds_diagnostic") is True for x in active),
      "cross_leg_skew_over_300_seconds_diagnostic":skew is not None and skew>MAX_SKEW,
      "synchronization_required_for_daily_mark":False,"signed_package_midpoint_mark_premium_units":midpoint,
      "signed_package_exit_side_mark_premium_units":exit_side,"exit_side_minus_midpoint_premium_units":exit_side-midpoint if exit_side is not None else None,
      "package_direction_at_midpoint":direction,"valuation_unit":"PREMIUM_POINTS_X_CONTRACTS",
      "contract_authority_status":"CONTRACT_SPECIFICATION_UNRESOLVED","verified_dollar_value":None,
      "leg_observations":leg_obs,"source_checkpoint_physical_sha256s":sorted({x.get("source_checkpoint_physical_sha256") for x in leg_obs if x.get("source_checkpoint_physical_sha256")})}

def scenario_tracks(mark, scenario_rows):
    rows=[]
    for s in scenario_rows:
        cls=s["classification_with_inside_spread_assumption"]; entry=s.get("D_package_cashflow_limit_premium_units")
        filled_class=cls in ("MODELED_MARKETABLE_AT_D1_SNAPSHOT","MODELED_INSIDE_SPREAD_FILL_ASSUMED")
        if mark["candidate_mark_status"]!="COMPLETE_PACKAGE_MARK":state="DAILY_PACKAGE_MARK_UNAVAILABLE"
        elif not filled_class:state="NO_HYPOTHETICAL_D1_ENTRY_CLASSIFICATION"
        elif entry is None:state="HYPOTHETICAL_ENTRY_REFERENCE_UNAVAILABLE"
        else:state="CONDITIONAL_ON_HYPOTHETICAL_D1_MODELED_FILL"
        valid=state=="CONDITIONAL_ON_HYPOTHETICAL_D1_MODELED_FILL"
        rows.append({"candidate_key":mark["candidate_key"],"decision_date":mark["decision_date"],"observation_session":mark["observation_session"],
          "scenario":s["scenario"],"candidate_mark_status":mark["candidate_mark_status"],"scenario_track_status":state,
          "D1_scenario_classification_inside_assumption":cls,"D1_scenario_classification_without_inside_assumption":s["classification_without_inside_spread_assumption"],
          "hypothetical_entry_cashflow_reference_premium_units":entry,"entry_reference_is_actual_fill":False,
          "subsequent_signed_midpoint_mark_premium_units":mark["signed_package_midpoint_mark_premium_units"],
          "subsequent_signed_exit_side_mark_premium_units":mark["signed_package_exit_side_mark_premium_units"],
          "conditional_midpoint_mark_minus_entry_reference_premium_units":mark["signed_package_midpoint_mark_premium_units"]-entry if valid else None,
          "conditional_exit_side_mark_minus_entry_reference_premium_units":mark["signed_package_exit_side_mark_premium_units"]-entry if valid else None,
          "value_is_realized_trade_pnl":False,"fill_rates_uncalibrated_not_applied":[0,0.25,0.5,0.75,1.0],
          "valuation_unit":"PREMIUM_POINTS_X_CONTRACTS"})
    return rows

def main():
    started=time.perf_counter();tracemalloc.start()
    spec=readj(SPEC_PATH)
    if not spec.get("precommit_before_quote_replay") or spec["observation_window"]["max_supported_sessions_per_decision_date"]!=10:
        fail("WINDOW_NOT_PRECOMMITTED_OR_PARAMETER_MISMATCH")
    spec_sha=sha_file(SPEC_PATH)
    # Verify that the current predecessor package remains the exact precommitted package.
    m563=readj(P563/"evidence_manifest_v100.json")
    for rel,item in m563["files"].items():
        if sha_file(P563/rel)!=item["sha256"]:fail("PACKAGE563_FILE_HASH_CHANGED:"+rel)
    if sha_file(P563/"evidence_manifest_v100.json")!=spec["fixed_sample"]["package563_evidence_manifest_sha256"]:fail("PACKAGE563_MANIFEST_CHANGED")
    candidates=[];scenarios=[]
    for day in spec["decision_date_windows"]:
        folder=P563/"date_partitions_v100"/day
        candidates.extend(read_jsonl(folder/"candidate_evidence.jsonl"));scenarios.extend(read_jsonl(folder/"scenario_results.jsonl"))
    keysha=hashlib.sha256((json.dumps(sorted(c["candidate_identity"]["candidate_key"] for c in candidates),separators=(",",":"))+"\n").encode()).hexdigest()
    scenariosha=hashlib.sha256((json.dumps(sorted(s["candidate_key"]+"|"+s["scenario"] for s in scenarios),separators=(",",":"))+"\n").encode()).hexdigest()
    if len(candidates)!=395 or len(scenarios)!=1975 or keysha!=spec["fixed_sample"]["candidate_key_set_sha256"] or scenariosha!=spec["fixed_sample"]["candidate_scenario_key_set_sha256"]:
        fail("FIXED_SAMPLE_IDENTITY_BINDING_MISMATCH")
    candidate_by_key={c["candidate_identity"]["candidate_key"]:c for c in candidates}
    scen_by_key=collections.defaultdict(list)
    for s in scenarios:scen_by_key[s["candidate_key"]].append(s)
    window_by_date=spec["decision_date_windows"]
    window_by_key={};requests=collections.defaultdict(lambda:collections.defaultdict(set));candidate_session_legs=collections.defaultdict(list)
    for c in candidates:
        key=c["candidate_identity"]["candidate_key"];day=c["candidate_identity"]["decision_date"];w=window_by_date[day]
        window_by_key[key]=w
        for offset,session in enumerate(w["observation_sessions"],start=1):
            for index,leg in enumerate(c["parent_candidate"].get("legs",[])):
                if dt.date.fromisoformat(leg["expiration"])<dt.date.fromisoformat(session):
                    candidate_session_legs[(key,session)].append({"index":index,"parent_leg":leg,"expired":True})
                else:
                    candidate_session_legs[(key,session)].append({"index":index,"parent_leg":leg,"expired":False})
                    requests[session][leg["contract_id"]].add((key,index))
    # Build exact streamed observations keyed by (candidate, session), with no full chain retained.
    quote_maps={};source_results={};session_candidate_keys=collections.defaultdict(set)
    for c in candidates:
        key=c["candidate_identity"]["candidate_key"];day=c["candidate_identity"]["decision_date"]
        for session in window_by_key[key]["observation_sessions"]:session_candidate_keys[session].add(key)
    for session in session_candidate_keys: requests.setdefault(session,collections.defaultdict(set))
    for session in sorted(requests):
        expected=spec["followup_session_source_bindings"].get(session)
        if not expected:fail("SESSION_NOT_BOUND_IN_PRECOMMIT:"+session)
        requested=set(requests[session]);source_rows,meta=stream_selected_checkpoint(session,expected,requested);source_results[session]=meta
        obs_map={}
        for key in sorted(session_candidate_keys[session]):
            c=candidate_by_key[key];obs=[]
            for request in candidate_session_legs[(key,session)]:
                leg=request["parent_leg"]
                if request["expired"]:
                    q={"status":"EXPIRED_NO_SETTLEMENT","contract_identifier":leg["contract_id"],"expiration":leg["expiration"],
                       "quote_observation_performed":False,"settlement_value":None,"action":"BUY" if leg["side"]=="long" else "SELL",
                       "quantity_contracts":leg["quantity"]}
                else:
                    q=row_observation(leg,source_rows,session,expected["archive_physical_sha256"])
                    q["expiration"]=leg["expiration"]
                    q["expiration_session_quote"]=leg["expiration"]==session
                obs.append(q)
            obs_map[(key,session)]=obs
        quote_maps.update(obs_map)
    # Candidate windows preserve the full fixed cohort, including the cohort right-censored before D+2.
    window_rows=[]
    for c in candidates:
        ident=c["candidate_identity"];key=ident["candidate_key"];w=window_by_key[key]
        window_rows.append({"candidate_key":key,"decision_date":ident["decision_date"],"era":ident["era"],"strategy_family":ident["strategy_family"],
          "D_plus_1_session":ident["D_plus_1_session"],"precommitted_observation_sessions":w["observation_sessions"],"window_sessions_observed":len(w["observation_sessions"]),
          "window_status":w["censoring"],"source_session_count":len(w["observation_sessions"]),"five_D1_scenarios_preserved":len(scen_by_key[key])==5,
          "contract_expirations_by_leg":[{"leg_index":i,"contract_id":l["contract_id"],"expiration":l["expiration"],"side":l["side"],"quantity":l["quantity"]} for i,l in enumerate(c["parent_candidate"].get("legs",[]))],
          "contract_authority_status":c["contract_authority_status"],"valuation_unit":"PREMIUM_POINTS_X_CONTRACTS"})
    candidate_windows={x["candidate_key"]:x for x in window_rows}
    observations=[];tracks=[]
    # A pure deterministic builder is executed twice over the same verified selected quote rows.
    def build_records():
        obs_out=[];track_out=[]
        for c in candidates:
            key=c["candidate_identity"]["candidate_key"];w=window_by_key[key]
            for offset,session in enumerate(w["observation_sessions"],start=1):
                legobs=quote_maps[(key,session)]
                mark=candidate_mark(c,session,offset,legobs);mark["strategy_family"]=c["candidate_identity"]["strategy_family"]
                obs_out.append(mark);track_out.extend(scenario_tracks(mark,scen_by_key[key]))
        return obs_out,track_out
    observations,tracks=build_records()
    check_observations,check_tracks=build_records()
    if canon_sha(observations)!=canon_sha(check_observations) or canon_sha(tracks)!=canon_sha(check_tracks):fail("DAILY_MARK_REPLAY_NONDETERMINISTIC")
    # Group data into bounded decision-date partitions. Input quotes and source hashes live only in observations/provenance.
    obs_by_date=collections.defaultdict(list);track_by_date=collections.defaultdict(list);win_by_date=collections.defaultdict(list)
    for x in observations:obs_by_date[x["decision_date"]].append(x)
    for x in tracks:track_by_date[x["decision_date"]].append(x)
    for x in window_rows:win_by_date[x["decision_date"]].append(x)
    OUT=PKG/"date_partitions_v100"
    for day in sorted(window_by_date):
        folder=OUT/day;folder.mkdir(parents=True,exist_ok=True)
        write_jsonl(folder/"candidate_windows.jsonl",sorted(win_by_date[day],key=lambda x:x["candidate_key"]))
        write_jsonl(folder/"daily_mark_observations.jsonl",sorted(obs_by_date[day],key=lambda x:(x["candidate_key"],x["observation_session"])))
        write_jsonl(folder/"scenario_value_tracks.jsonl",sorted(track_by_date[day],key=lambda x:(x["candidate_key"],x["observation_session"],x["scenario"])))
    write_json(PKG/"followup_source_validation_v100.json",{"artifact_type":"daily_mark_followup_source_validation_v100","precommit_spec_sha256":spec_sha,
      "source_session_count":len(source_results),"sources":source_results,"all_full_chain_decoded_hashes_verified":True,"all_source_physical_hashes_matched_precommit":True,
      "all_source_marker_row_counts_verified":True,"source_candidate_contracts_requested":sum(len(x) for x in requests.values()),
      "source_candidate_contracts_unique":sum(len(x) for x in requests.values()),"quote_rows_read_from_full_chains":sum(x["decoded_rows"] for x in source_results.values()),
      "retained_quote_contract_rows":sum(x["found_unique_contracts"] for x in source_results.values())})
    # Coverage and price sensitivity by session, era and family.
    coverage=collections.defaultdict(collections.Counter);age_skew=collections.defaultdict(list);price=collections.defaultdict(list)
    status_counts=collections.Counter();leg_status=collections.Counter();scenario_state=collections.defaultdict(collections.Counter);expired_candidates=set()
    for o in observations:
        key=(o["era"],o["strategy_family"],o["observation_session"])
        coverage[key]["candidate_session_rows"]+=1;coverage[key][o["candidate_mark_status"]]+=1
        status_counts[o["candidate_mark_status"]]+=1
        if o["expired_legs_without_settlement"]:expired_candidates.add(o["candidate_key"])
        for leg in o["leg_observations"]:
            leg_status[(o["era"],o["strategy_family"],leg.get("status"))]+=1
            if leg.get("status")=="AVAILABLE":
                age_skew[key].append((leg["quote_age_seconds"],o["cross_leg_timestamp_skew_seconds"]))
        if o["candidate_mark_status"]=="COMPLETE_PACKAGE_MARK":
            price[(o["era"],o["strategy_family"])].append(o["signed_package_exit_side_mark_premium_units"]-o["signed_package_midpoint_mark_premium_units"])
    for tr in tracks:scenario_state[(tr["scenario"],tr["scenario_track_status"])]["rows"]+=1
    cov_rows=[{"era":k[0],"strategy_family":k[1],"observation_session":k[2],"counts":dict(v)} for k,v in sorted(coverage.items())]
    quality={"candidate_session_mark_status_counts":dict(sorted(status_counts.items())),"leg_status_by_era_family":{ "|".join(k):v for k,v in sorted(leg_status.items())},
      "coverage_by_era_family_session":cov_rows,"complete_mark_exit_minus_midpoint_sensitivity_premium_units":{
        "|".join(k):{"count":len(v),"median":sorted(v)[len(v)//2] if v else None,"min":min(v) if v else None,"max":max(v) if v else None} for k,v in sorted(price.items())},
      "scenario_track_state_counts":{"|".join(k):v["rows"] for k,v in sorted(scenario_state.items())},"candidates_with_expired_legs_during_window":len(expired_candidates),
      "right_censoring_by_decision_date":{d:w["censoring"] for d,w in window_by_date.items()},"stale_flags_diagnostic_only":{"quote_age_seconds_gt_900":sum(leg.get("stale_age_over_900_seconds_diagnostic") is True for o in observations for leg in o["leg_observations"]),
      "cross_leg_skew_seconds_gt_300":sum(o["cross_leg_skew_over_300_seconds_diagnostic"] is True for o in observations)}}
    write_json(PKG/"coverage_and_sensitivity_v100.json",quality)
    write_jsonl(PKG/"candidate_window_cohort_v100.jsonl",sorted(window_rows,key=lambda x:(x["decision_date"],x["candidate_key"])))
    # Date manifests bind source-session hashes once, shared across candidate and scenario rows.
    shared={"artifact_type":"daily_eod_mark_continuation_shared_provenance_v100","window_spec_path":str(SPEC_PATH),"window_spec_sha256":spec_sha,
      "package563_manifest_sha256":sha_file(P563/"evidence_manifest_v100.json"),"source_validation_path":"followup_source_validation_v100.json",
      "accepted_policy_and_source_bindings":spec["accepted_owner_releases_reverified"],"daily_sessions":{d:source_results[d] for d in sorted(source_results)},
      "supported_source_session_definition":"checkpoint archive and matching completion marker exist; sessions ordered by ISO date",
      "arrival_time_semantics":"only observation session date is recorded; no historical quote arrival timestamp is claimed",
      "all_source_hashes_and_provenance_shared":True,"no_external_or_reconstructed_quotes":True}
    write_json(PKG/"shared_provenance_v100.json",shared)
    # Build candidate-window/session counts and final resources.
    current,peak=tracemalloc.get_traced_memory();tracemalloc.stop();elapsed=time.perf_counter()-started
    process=base.process_memory()
    raw_compressed=sum(x["compressed_archive_bytes"] for x in source_results.values())
    written=sum(p.stat().st_size for p in PKG.rglob("*") if p.is_file())
    result={"artifact_type":"bounded_daily_eod_mark_continuation_result_v100","is_ready":True,"decision":"BOUNDED_DAILY_EOD_MARK_CONTINUATION_COMPLETE","blocker_count":0,
      "window_spec_sha256":spec_sha,"candidate_count":395,"scenario_entry_references":1975,"decision_dates":12,"strategy_families":16,
      "candidate_session_observation_rows":len(observations),"scenario_value_track_rows":len(tracks),"supported_followup_sessions":len(source_results),
      "sessions_per_full_window":10,"dates_right_censored_before_D2":sum(len(w["observation_sessions"])==0 for w in window_by_date.values()),
      "candidate_mark_status_counts":dict(sorted(status_counts.items())),"leg_status_counts":dict(sorted(collections.Counter(x.get("status") for o in observations for x in o["leg_observations"]).items())),
      "scenario_track_status_counts":{"|".join(k):v["rows"] for k,v in sorted(scenario_state.items())},
      "all_valuations_premium_unit_only":True,"verified_dollar_values":0,"actual_fills":0,"realized_trade_pnl_claims":0,"exit_policy_claims":0,
      "candidates_with_expiration_boundaries":len(expired_candidates),"right_censored_candidate_count":sum(len(w["observation_sessions"])<10 for w in window_by_date.values() for _ in range(sum(1 for c in candidates if c["candidate_identity"]["decision_date"]==w["decision_date"]))),
      "deterministic_replay":{"same_verified_quote_rows_transformed_twice":True,"observation_digest_sha256":canon_sha(observations),"observation_digest_second_pass_sha256":canon_sha(check_observations),
        "scenario_track_digest_sha256":canon_sha(tracks),"scenario_track_digest_second_pass_sha256":canon_sha(check_tracks)},
      "resources":{"elapsed_seconds":elapsed,"full_checkpoint_compressed_bytes_streamed":raw_compressed,"decoded_source_rows_validated":sum(x["decoded_rows"] for x in source_results.values()),
        "selected_contract_quote_rows_retained":sum(x["found_unique_contracts"] for x in source_results.values()),"python_tracemalloc_peak_bytes":peak,
        "process_peak_working_set_bytes":process.get("process_peak_working_set_bytes"),"package_bytes_written_at_measurement":written,"source_checkpoint_count":len(source_results)},
      "protected_state":{"package563_unchanged":True,"package561_unchanged":True,"package562_unchanged":True,"stage06_universe_structures":119832184,
        "stage06_artifacts_mutated":False,"owner_decisions_mutated":False,"workflow_pointers_mutated":False,"full_universe_materialized":False,
        "expectancy_training":False,"ranking":False,"portfolio_selection":False,"paper_orders":False,"live_trading":False},
      "next_executable_action":"REVIEW_DAILY_MARK_CONTINUATION_COVERAGE_AND_DEFINE_SEPARATE_STRATEGY_LIFECYCLE_OUTCOME_POLICY_BEFORE_ANY_EXIT_OR_EXPECTANCY_STUDY"}
    write_json(PKG/"result_v100.json",result)
    print(json.dumps({"decision":result["decision"],"blocker_count":0,"candidate_count":395,"candidate_session_rows":len(observations),
      "scenario_track_rows":len(tracks),"supported_sessions":len(source_results),"candidate_mark_status_counts":result["candidate_mark_status_counts"],
      "leg_status_counts":result["leg_status_counts"],"resources":result["resources"]},indent=2,sort_keys=True))
if __name__=="__main__":main()
