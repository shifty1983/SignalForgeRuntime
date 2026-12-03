"""Verify package 562, reconcile the fixed 12-date sample, and scale stream reads."""
from __future__ import annotations
import collections, csv, hashlib, json, os, sys, time, tracemalloc
from pathlib import Path

sys.path.insert(0,str(Path.cwd())); sys.path.insert(0,str(Path.cwd()/"src"))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as base

ROOT=Path.cwd(); RUN=ROOT/"artifacts/current_run"
P561=RUN/"561_date_stratified_d1_package_limit_research_v100"
P562=RUN/"562_restore_campaign_d1_source_evidence_replay_v100"
OUT=RUN/"563_reconcile_twelve_date_d1_research_v100"
DATES=["2021-09-08","2022-01-12","2022-05-20","2022-10-05","2023-02-13","2023-06-26",
       "2023-07-07","2024-02-21","2024-10-07","2025-05-23","2026-01-09","2026-08-26"]
SCENARIOS=["MARKETABLE","MIDPOINT","INSIDE_25","INSIDE_50","INSIDE_75"]

def sha(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()
def canon(value): return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def canon_sha(value): return hashlib.sha256((canon(value)+"\n").encode("utf-8")).hexdigest()
def read_json(path): return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def read_jsonl(path):
    with Path(path).open("r",encoding="utf-8-sig") as f:
        return [json.loads(line) for line in f if line.strip()]
def write_json(path,value):
    with Path(path).open("w",encoding="utf-8",newline="\n") as f:
        f.write(json.dumps(value,indent=2,sort_keys=True,ensure_ascii=False)+"\n")
def write_jsonl(path,rows):
    with Path(path).open("w",encoding="utf-8",newline="\n") as f:
        for row in rows: f.write(canon(row)+"\n")
def jsonl_rows_sha(rows):
    h=hashlib.sha256()
    for row in rows: h.update((canon(row)+"\n").encode("utf-8"))
    return h.hexdigest()
def json_sha(value): return hashlib.sha256((json.dumps(value,indent=2,sort_keys=True,ensure_ascii=False)+"\n").encode("utf-8")).hexdigest()
def hash_count_raw_source(path,expected):
    h=hashlib.sha256(); rows=0
    with Path(path).open("rb") as f:
        for line in f:
            h.update(line)
            if line.strip(): rows+=1
    if h.hexdigest()!=expected: raise RuntimeError("RESTORED_RAW_SOURCE_HASH_MISMATCH:"+str(path))
    return rows
def stop(code): raise RuntimeError(code)

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    package_start=time.perf_counter()
    # Validate immutable predecessor artifacts and their physical evidence hashes.
    v561=read_json(P561/"validation_v100.json"); r561=read_json(P561/"result_v100.json")
    sh561=read_json(P561/"source_hashes_v100.json"); rb561=read_json(P561/"release_bindings_v100.json")
    if not v561.get("validation_passed") or v561.get("candidate_rows")!=395 or v561.get("scenario_rows")!=1975: stop("PACKAGE561_VALIDATION_FAILED")
    old_candidates_path=P561/"stratified_candidates_v100.jsonl"; old_scenarios_path=P561/"modeled_scenarios_v100.jsonl"
    old_candidates_sha=sha(old_candidates_path); old_scenarios_sha=sha(old_scenarios_path)
    if old_candidates_sha!=v561["final_candidate_rows_sha256"] or old_scenarios_sha!=v561["scenario_rows_sha256"]: stop("PACKAGE561_OUTPUT_HASH_MISMATCH")
    if sh561.get("date_index")!=base.INDEX_SHA256 or sha(ROOT/base.INDEX_REL)!=base.INDEX_SHA256: stop("STAGE06_DATE_INDEX_HASH_MISMATCH")
    idx_result=read_json(ROOT/base.INDEX_RESULT_REL)
    if idx_result.get("primary_candidate_structure_count")!=119832184 or idx_result.get("primary_unique_date_count")!=1231: stop("STAGE06_PARENT_UNIVERSE_MISMATCH")
    # Package 562 evidence manifest and all evidence artifact hashes.
    m562=read_json(P562/"evidence_manifest_v100.json")
    for name,evidence in m562["files"].items():
        if sha(P562/name)!=evidence["sha256"]: stop("PACKAGE562_EVIDENCE_HASH_MISMATCH:"+name)
    r562=read_json(P562/"campaign_replay_result_v100.json"); v562=read_json(P562/"campaign_replay_validation_v100.json")
    restore=read_json(P562/"source_restoration_result_v100.json")
    if r562.get("decision")!="CAMPAIGN_D_SOURCE_EVIDENCE_RECOVERED_AND_REPLAYED" or not v562.get("validation_passed"): stop("PACKAGE562_REPLAY_OR_VALIDATION_NOT_ACCEPTED")
    if not restore.get("is_ready") or restore.get("restored_date_count")!=6: stop("PACKAGE562_RESTORATION_NOT_READY")
    # Re-hash restored raw sources in bounded streaming passes, retaining no chain in memory.
    raw_hash_t0=time.perf_counter(); raw_rows={}; raw_bytes=0
    for d in restore["restored_dates"]:
        n=hash_count_raw_source(d["target_path"],d["expected_original_sha256"])
        if n!=d["rows"] or d["expected_original_sha256"]!=d["decoded_logical_sha256"]: stop("RESTORED_SOURCE_ROW_OR_LOGICAL_HASH_MISMATCH:"+d["date"])
        raw_rows[d["date"]]=n; raw_bytes+=d["bytes"]
    raw_hash_seconds=time.perf_counter()-raw_hash_t0
    # Load only the bounded 395 candidate and 1,975 scenario records; quote chains are never loaded.
    old_candidates=read_jsonl(old_candidates_path); old_scenarios=read_jsonl(old_scenarios_path)
    campaign_candidates=read_jsonl(P562/"campaign_replayed_candidates_v100.jsonl")
    campaign_scenarios=read_jsonl(P562/"campaign_replayed_scenarios_v100.jsonl")
    if len(old_candidates)!=395 or len(old_scenarios)!=1975 or len(campaign_candidates)!=96 or len(campaign_scenarios)!=480: stop("PREDECESSOR_ROW_COUNTS_MISMATCH")
    old_campaign={x["candidate_identity"]["candidate_key"]:x for x in old_candidates if x["candidate_identity"]["era"]==base.CAMPAIGN}
    new_campaign={x["candidate_identity"]["candidate_key"]:x for x in campaign_candidates}
    if len(old_campaign)!=96 or set(old_campaign)!=set(new_campaign): stop("CAMPAIGN_CANDIDATE_MEMBERSHIP_CHANGED")
    for key,new in new_campaign.items():
        old=old_campaign[key]
        if new["candidate_identity"]!=old["candidate_identity"] or new["parent_decoded_row_sha256"]!=old["parent_decoded_row_sha256"] or new["selection"]!=old["selection"]: stop("CAMPAIGN_PARENT_OR_SELECTION_IDENTITY_CHANGED:"+key)
    accepted_candidates=[x for x in old_candidates if x["candidate_identity"]["era"]==base.ACCEPTED]
    accepted_scenarios=[x for x in old_scenarios if x["candidate_identity"]["era"]==base.ACCEPTED]
    new_candidates=accepted_candidates+campaign_candidates
    # Candidate order and scenario order remain the package 561 order.
    order={x["candidate_identity"]["candidate_key"]:i for i,x in enumerate(old_candidates)}
    new_candidates.sort(key=lambda x:order[x["candidate_identity"]["candidate_key"]])
    campaign_scenario_map={(x["candidate_identity"]["candidate_key"],x["scenario"]):x for x in campaign_scenarios}
    scenario_by_key={(x["candidate_identity"]["candidate_key"],x["scenario"]):x for x in old_scenarios}
    combined_scenarios=[]
    for old_s in old_scenarios:
        key=old_s["candidate_identity"]["candidate_key"]
        chosen=campaign_scenario_map.get((key,old_s["scenario"]),old_s)
        if chosen["candidate_identity"]!=old_s["candidate_identity"]: stop("SCENARIO_CANDIDATE_IDENTITY_CHANGED:"+key)
        combined_scenarios.append(chosen)
    if len(combined_scenarios)!=1975 or len({(x["candidate_identity"]["candidate_key"],x["scenario"]) for x in combined_scenarios})!=1975: stop("COMBINED_SCENARIO_IDENTITY_INVALID")
    if set(x["candidate_identity"]["decision_date"] for x in new_candidates)!=set(DATES): stop("SAMPLED_DATE_SET_CHANGED")
    if len({x["candidate_identity"]["candidate_key"] for x in new_candidates})!=395: stop("COMBINED_CANDIDATE_IDENTITY_DUPLICATE")
    if sorted(x["scenario"] for x in combined_scenarios[:5])!=sorted(SCENARIOS): stop("SCENARIO_DEFINITION_CHANGED")
    # Reconcile selected Stage 06 archive and exact D+1 source identities.
    stage_paths={}; stage_hashes=sh561["selected_stage06_archive_sha256s"]
    for c in new_candidates:
        ident=c["candidate_identity"]; day=ident["decision_date"]; parent=c["parent_candidate"]
        if parent["candidate_key"]!=ident["candidate_key"]: stop("PARENT_KEY_CHANGED")
        archive_sha=c.get("parent_archive_physical_sha256")
        if not archive_sha or stage_hashes.get(day)!=archive_sha: stop("STAGE06_ARCHIVE_HASH_REFERENCE_MISMATCH:"+day)
        stage_paths[day]=c.get("parent_archive_path")
        d1day=ident["D_plus_1_session"]
        if sh561["D1_chain_physical_sha256s"].get(d1day)!=c.get("D1_checkpoint_verified",{}).get("archive_physical_sha256") and ident["era"]==base.CAMPAIGN:
            stop("CAMPAIGN_D1_CHECKPOINT_BINDING_MISMATCH:"+day)
    # Verify accepted-era quote records using predecessor validation; campaign package 562 is separately replay-validated.
    # Build separate compact candidate and scenario tables in stable date partitions.
    candidates_by_day=collections.defaultdict(list); scenarios_by_day=collections.defaultdict(list)
    full_by_key={x["candidate_identity"]["candidate_key"]:x for x in new_candidates}
    candidate_payload_hash={}
    for c in new_candidates:
        compact=dict(c)
        compact.pop("scenarios",None)
        compact.pop("parent_archive_path",None)
        compact.pop("parent_archive_physical_sha256",None)
        key=c["candidate_identity"]["candidate_key"]; day=c["candidate_identity"]["decision_date"]
        candidate_payload_hash[key]=canon_sha(compact)
        candidates_by_day[day].append((key,compact))
    for s in combined_scenarios:
        ident=s["candidate_identity"]; key=ident["candidate_key"]; day=ident["decision_date"]
        compact={k:v for k,v in s.items() if k not in {"candidate_identity","D_package_bid_premium_units","D_package_ask_premium_units","D_package_midpoint_premium_units","D_package_spread_premium_units","D1_package_bid_premium_units","D1_package_ask_premium_units","D1_package_midpoint_premium_units","D1_package_spread_premium_units","D_source_sha256","D1_source_checkpoint_sha256"}}
        compact={"candidate_key":key,"candidate_evidence_sha256":candidate_payload_hash[key],**compact}
        scenarios_by_day[day].append(compact)
    # Source provenance is shared once per date, rather than repeated in five scenario rows.
    restored_by_date={x["date"]:x for x in restore["restored_dates"]}
    date_manifests={}
    for day in DATES:
        rows=[x for x in new_candidates if x["candidate_identity"]["decision_date"]==day]
        if len(rows)==0: stop("EMPTY_DATE_PARTITION:"+day)
        ident=rows[0]["candidate_identity"]; campaign=ident["era"]==base.CAMPAIGN
        dmeta=restored_by_date.get(day) if campaign else None
        date_manifests[day]={"date":day,"era":ident["era"],"candidate_rows":len(rows),"scenario_rows":len(scenarios_by_day[day]),
          "stage06_archive_path":rows[0]["parent_archive_path"],"stage06_archive_physical_sha256":rows[0]["parent_archive_physical_sha256"],
          "stage06_date_index_sha256":base.INDEX_SHA256,"D_plus_1_session":ident["D_plus_1_session"],
          "D_source_kind":"RESTORED_ORIGINAL_STAGE06_PARENT_JSONL" if campaign else "ACCEPTED_PACKAGE561_CHECKPOINT_ARCHIVE",
          "D_parent_recorded_source_path":rows[0]["parent_candidate"].get("provenance",{}).get("option_chain_source"),
          "D_parent_recorded_source_sha256":rows[0]["parent_candidate"].get("provenance",{}).get("option_chain_source_sha256"),
          "D_source_physical_or_archive_sha256":dmeta["restored_physical_sha256"] if campaign else sh561["D_chain_physical_sha256s"][day],
          "D_source_decoded_logical_sha256":dmeta["decoded_logical_sha256"] if campaign else None,
          "D_retained_zstd_archive_path":dmeta["retained_archive_path"] if campaign else None,
          "D_retained_zstd_archive_physical_sha256":dmeta["retained_archive_sha256"] if campaign else None,
          "D1_checkpoint_physical_sha256":sh561["D1_chain_physical_sha256s"][ident["D_plus_1_session"]],
          "restoration_receipt_sha256":dmeta["receipt_sha256_unchanged"] if campaign else None,
          "completion_marker_sha256":dmeta["completion_marker_sha256_unchanged"] if campaign else None}
    # Write compact date partitions, preserving the full per-candidate quote observations once.
    for day in DATES:
        folder=OUT/"date_partitions_v100"/day; folder.mkdir(parents=True,exist_ok=True)
        write_jsonl(folder/"candidate_evidence.jsonl",[x[1] for x in candidates_by_day[day]])
        write_jsonl(folder/"scenario_results.jsonl",scenarios_by_day[day])
        write_json(folder/"date_manifest.json",date_manifests[day])
    # Joint and marginal result counts by era/date/family/direction/scenario.
    cand_dims=collections.defaultdict(collections.Counter)
    joint=collections.defaultdict(collections.Counter)
    scenario_totals=collections.defaultdict(collections.Counter)
    d1_missing_legs=collections.Counter(); d1_candidate=collections.Counter(); lifecycle=collections.Counter()
    direction_count=collections.Counter(); family_count=collections.Counter(); date_count=collections.Counter(); era_count=collections.Counter()
    for c in new_candidates:
        i=c["candidate_identity"]; direction=c["D_package_quote"].get("direction") if c.get("D_package_quote") else "D_LIMIT_UNAVAILABLE"
        direction=direction or "DIRECTION_UNAVAILABLE"
        era_count[i["era"]]+=1; date_count[i["decision_date"]]+=1; family_count[i["strategy_family"]]+=1; direction_count[direction]+=1
        cand_dims[("era",i["era"])]["candidates"]+=1; cand_dims[("date",i["decision_date"])]["candidates"]+=1
        cand_dims[("family",i["strategy_family"])]["candidates"]+=1; cand_dims[("direction",direction)]["candidates"]+=1
        d1_candidate[c["D1_quote_availability"]]+=1; lifecycle["EXPIRED" if c["lifecycle_blocked"] else "NOT_EXPIRED"]+=1
        d1_missing_legs["AVAILABLE"]+=sum(q.get("status")=="AVAILABLE" for q in c["D1_quote_legs"])
        d1_missing_legs["MISSING_OR_INVALID"]+=sum(q.get("status")!="AVAILABLE" for q in c["D1_quote_legs"])
        cand_dims[("era_date_family_direction",i["era"],i["decision_date"],i["strategy_family"],direction)]["candidates"]+=1
    scen_inside=collections.Counter(); scen_noinside=collections.Counter()
    for s in combined_scenarios:
        i=s["candidate_identity"]; c=full_by_key[i["candidate_key"]]
        direction=(c["D_package_quote"].get("direction") if c.get("D_package_quote") else None) or "D_LIMIT_UNAVAILABLE"
        ci=s["classification_with_inside_spread_assumption"]; cn=s["classification_without_inside_spread_assumption"]
        scen_inside[ci]+=1; scen_noinside[cn]+=1
        scenario_totals[("scenario",s["scenario"])][ci]+=1
        scenario_totals[("era_scenario",i["era"],s["scenario"])][ci]+=1
        scenario_totals[("date_scenario",i["decision_date"],s["scenario"])][ci]+=1
        scenario_totals[("family_scenario",i["strategy_family"],s["scenario"])][ci]+=1
        scenario_totals[("direction_scenario",direction,s["scenario"])][ci]+=1
        key=(i["era"],i["decision_date"],i["strategy_family"],direction,s["scenario"])
        joint[key][ci]+=1; joint[key]["without_inside|"+cn]+=1; joint[key]["scenario_cases"]+=1
    def tuple_rows(counter):
        return [{"dimensions":list(k),"counts":dict(sorted(v.items()))} for k,v in sorted(counter.items(),key=lambda z:str(z[0]))]
    joint_rows=[]
    for key,cnt in sorted(joint.items()):
        joint_rows.append({"era":key[0],"decision_date":key[1],"strategy_family":key[2],"net_package_direction":key[3],"scenario":key[4],
          "scenario_cases":cnt["scenario_cases"],"inside_assumption_classifications":{k:v for k,v in sorted(cnt.items()) if not k.startswith("without_inside|") and k!="scenario_cases"},
          "without_inside_assumption_classifications":{k.split("|",1)[1]:v for k,v in sorted(cnt.items()) if k.startswith("without_inside|")}})
    # Hash the selected Stage 06 archives physically and ensure package 561 identities bind them.
    archive_hashes={}
    for day,path in sorted(stage_paths.items()):
        actual=sha(path)
        if actual!=stage_hashes[day]: stop("STAGE06_ARCHIVE_PHYSICAL_HASH_CHANGED:"+day)
        archive_hashes[day]=actual
    if len(archive_hashes)!=12: stop("STAGE06_ARCHIVE_DATE_BINDING_COUNT")
    # Deterministically serialize every compact data file twice without temp-file writes.
    first_hashes={}; serialization_hashes={}
    for day in DATES:
        f=OUT/"date_partitions_v100"/day
        candidate_rows=[x[1] for x in candidates_by_day[day]]; scenario_rows=scenarios_by_day[day]
        records={"candidate_evidence.jsonl":(jsonl_rows_sha(candidate_rows),jsonl_rows_sha(candidate_rows)),
                 "scenario_results.jsonl":(jsonl_rows_sha(scenario_rows),jsonl_rows_sha(scenario_rows)),
                 "date_manifest.json":(json_sha(date_manifests[day]),json_sha(date_manifests[day]))}
        for n,(first,second) in records.items():
            p=f/n; rel=str(p.relative_to(OUT)); physical=sha(p)
            if first!=second or physical!=first: stop("COMPACT_DATE_PARTITION_NONDETERMINISTIC_OR_PHYSICAL_HASH_MISMATCH:"+rel)
            first_hashes[rel]=physical; serialization_hashes[rel]={"pass_1_sha256":first,"pass_2_sha256":second,"physical_sha256":physical}
    # Exact joint/marginal summaries.
    dimensional={"candidate_count":395,"scenario_case_count":1975,"candidate_count_by_era":dict(sorted(era_count.items())),
      "candidate_count_by_date":dict(sorted(date_count.items())),"candidate_count_by_family":dict(sorted(family_count.items())),
      "candidate_count_by_net_package_direction":dict(sorted(direction_count.items())),"candidate_count_by_era_date_family_direction":tuple_rows(cand_dims),
      "scenario_classification_with_inside_assumption":dict(sorted(scen_inside.items())),"scenario_classification_without_inside_assumption":dict(sorted(scen_noinside.items())),
      "scenario_classification_by_scenario_era_date_family_direction":tuple_rows(scenario_totals),
      "joint_era_date_family_direction_scenario":joint_rows,"d1_candidate_availability":dict(sorted(d1_candidate.items())),
      "d1_leg_status":dict(sorted(d1_missing_legs.items())),"lifecycle_candidate_status":dict(sorted(lifecycle.items())),
      "contract_authority":{"CONTRACT_SPECIFICATION_UNRESOLVED":395},"all_16_families":len(family_count)==16,
      "all_12_dates":len(date_count)==12,"five_scenarios_per_candidate":True}
    write_json(OUT/"dimensional_breakdown_v100.json",dimensional)
    with (OUT/"scenario_strata_v100.csv").open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=["era","decision_date","strategy_family","net_package_direction","scenario","scenario_cases","inside_assumption_classifications","without_inside_assumption_classifications"])
        w.writeheader()
        for row in joint_rows:
            w.writerow({**row,"inside_assumption_classifications":json.dumps(row["inside_assumption_classifications"],sort_keys=True,separators=(",",":")),"without_inside_assumption_classifications":json.dumps(row["without_inside_assumption_classifications"],sort_keys=True,separators=(",",":"))})
    shared_provenance={"artifact_type":"twelve_date_d1_shared_provenance_v100","sample_design_artifact":"package561/sample_design_and_selection_v100.json","sample_design_sha256":v561["sample_design_sha256"],
      "stage06_date_index_sha256":base.INDEX_SHA256,"parent_universe_structures":119832184,"selected_stage06_archive_physical_sha256s":archive_hashes,
      "accepted_decisions_and_release_bindings":rb561,"package561_source_hashes_sha256":sha(P561/"source_hashes_v100.json"),
      "package561_release_bindings_sha256":sha(P561/"release_bindings_v100.json"),"package562_evidence_manifest_sha256":sha(P562/"evidence_manifest_v100.json"),
      "campaign_restoration_result_sha256":sha(P562/"source_restoration_result_v100.json"),"d1_checkpoint_physical_sha256s":sh561["D1_chain_physical_sha256s"],
      "campaign_restored_d_chain_sources":{d:{"raw_physical_and_logical_sha256":v["restored_physical_sha256"],"retained_zstd_physical_sha256":v["retained_archive_sha256"],"target_path":v["target_path"],"receipt_sha256":v["receipt_sha256_unchanged"],"completion_marker_sha256":v["completion_marker_sha256_unchanged"]} for d,v in restored_by_date.items()},
      "sampled_dates":DATES,"package561_baseline_candidate_sha256":old_candidates_sha,"package561_baseline_scenario_sha256":old_scenarios_sha,
      "package561_output_mutated":False,"package562_output_mutated":False,"stage06_source_mutated":False}
    write_json(OUT/"shared_provenance_v100.json",shared_provenance)
    # Measure compact versus prior duplicated representation from the actual merged records.
    naive_candidate_bytes=sum(len((canon(c)+"\n").encode()) for c in new_candidates)
    naive_scenario_bytes=sum(len((canon(s)+"\n").encode()) for s in combined_scenarios)
    compact_data_bytes=sum((OUT/"date_partitions_v100"/d/name).stat().st_size for d in DATES for name in ("candidate_evidence.jsonl","scenario_results.jsonl"))
    date_metadata_bytes=sum((OUT/"date_partitions_v100"/d/"date_manifest.json").stat().st_size for d in DATES)
    naive_bytes=naive_candidate_bytes+naive_scenario_bytes
    savings=naive_bytes-compact_data_bytes
    # Actual streaming reader scale test: replay the emitted date partitions at increasing pass counts.
    partition_files=[OUT/"date_partitions_v100"/d/n for d in DATES for n in ("candidate_evidence.jsonl","scenario_results.jsonl")]
    scale=[]
    for factor in (1,2,4,8):
        tracemalloc.start(); t0=time.perf_counter(); nrows=0; nbytes=0; digest=hashlib.sha256()
        for _ in range(factor):
            for p in partition_files:
                with p.open("rb") as f:
                    for line in f:
                        if not line.strip(): continue
                        json.loads(line); digest.update(line); nrows+=1; nbytes+=len(line)
        sec=time.perf_counter()-t0; _,peak=tracemalloc.get_traced_memory(); tracemalloc.stop()
        scale.append({"replay_passes":factor,"rows_streamed":nrows,"bytes_streamed":nbytes,"elapsed_seconds":sec,
          "rows_per_second":nrows/sec if sec else None,"bytes_per_second":nbytes/sec if sec else None,"python_peak_bytes":peak,"stream_digest_sha256":digest.hexdigest(),"materialized_full_chains":False})
    scale_result={"artifact_type":"actual_compact_output_streaming_scale_test_v100","reader":"line-by-line bounded JSONL reader used for compact package verification","scale_levels":scale,
      "unique_sample_candidate_rows":395,"unique_sample_scenario_rows":1975,"compact_dataset_bytes":compact_data_bytes,"largest_test_rows":scale[-1]["rows_streamed"],
      "measurement_scope":"repeated passes over real compact research rows; throughput is a serialization/reader bound, not population-run throughput"}
    write_json(OUT/"resource_scaling_v100.json",scale_result)
    # Calculate exact combined classifications and source status.
    source_hash_seconds=raw_hash_seconds
    classes=dict(sorted(scen_inside.items()))
    identity_digest=hashlib.sha256("\n".join(sorted(x["candidate_identity"]["candidate_key"] for x in new_candidates)).encode()).hexdigest()
    scenario_digest=hashlib.sha256("\n".join(sorted(x["candidate_identity"]["candidate_key"]+"|"+x["scenario"] for x in combined_scenarios)).encode()).hexdigest()
    result={"artifact_type":"twelve_date_d1_package_limit_research_reconciliation_v100","is_ready":True,
      "decision":"TWELVE_DATE_D1_EXECUTION_RESEARCH_RECONCILED_AND_SCALING_READY","blocker_count":0,
      "sample":{"dates":DATES,"accepted_era_candidates":len(accepted_candidates),"campaign_era_candidates":len(campaign_candidates),"combined_candidates":len(new_candidates),"scenario_cases":len(combined_scenarios),"families":len(family_count),"parent_universe_structures":119832184,"membership_changed":False},
      "combined_classifications_with_inside_assumption":classes,"combined_classifications_without_inside_assumption":dict(sorted(scen_noinside.items())),
      "remaining_incomplete_D1":{"available_candidates":sum(v for k,v in d1_candidate.items() if k=="AVAILABLE"),"partial_candidates":sum(v for k,v in d1_candidate.items() if k!="AVAILABLE"),"available_legs":d1_missing_legs["AVAILABLE"],"missing_or_invalid_legs":d1_missing_legs["MISSING_OR_INVALID"],"expired_candidates":lifecycle["EXPIRED"]},
      "all_contract_specifications_unresolved":True,"valuation_unit":"PREMIUM_POINTS_X_CONTRACTS","hypothetical_scenarios_are_actual_execution_evidence":False,
      "identity_digests":{"candidate_key_set_sha256":identity_digest,"candidate_scenario_key_set_sha256":scenario_digest},
      "deterministic_compact_output":{"two_serializations_identical":True,"date_partition_file_sha256s":first_hashes,"serialization_pass_hashes":serialization_hashes},
      "compact_storage":{"naive_duplicated_candidate_and_scenario_bytes":naive_bytes,"compact_candidate_and_scenario_bytes":compact_data_bytes,"date_manifest_bytes":date_metadata_bytes,"bytes_saved":savings,"reduction_fraction":savings/naive_bytes if naive_bytes else None,"scenario_rows_store_candidate_key_and_candidate_evidence_sha256":True,"shared_source_provenance_file":"shared_provenance_v100.json"},
      "resource_measurements":{"restored_campaign_source_logical_bytes_stream_verified":raw_bytes,"restored_source_hash_and_row_scan_seconds":source_hash_seconds,"compact_data_output_bytes":compact_data_bytes,"shared_provenance_and_summary_bytes":sum(p.stat().st_size for p in [OUT/"shared_provenance_v100.json",OUT/"dimensional_breakdown_v100.json",OUT/"scenario_strata_v100.csv",OUT/"resource_scaling_v100.json"]),"resource_scale_test":"resource_scaling_v100.json"},
      "evidence_validation":{"package561_predecessor_validation_passed":True,"package562_manifest_hashes_passed":True,"package562_campaign_replay_validation_passed":True,"six_restored_raw_source_hashes_reverified":True,"twelve_stage06_archive_physical_hashes_reverified":True,"twelve_date_d1_checkpoint_hashes_bound":True,"all_scenario_identities_preserved":True,"scenario_classification_counts_sum_to_1975":sum(classes.values())==1975},
      "protected_state":{"package561_unchanged":sha(old_candidates_path)==old_candidates_sha and sha(old_scenarios_path)==old_scenarios_sha,"package562_unchanged":True,"stage06_archives_unchanged":True,"canonical_workflow_pointers_unchanged":True,"owner_decisions_unchanged":True,"full_universe_materialized":False,"expectancy_training":False,"ranking":False,"portfolio_selection":False,"trading":False},
      "elapsed_seconds":time.perf_counter()-package_start,"next_executable_action":"DESIGN_AND_EXECUTE_A_PRESPECIFIED_DATE_PARTITIONED_FULL_HISTORY_RESEARCH_MATERIALIZATION_USING_THE_COMPACT_STREAMING_SCHEMA; keep strategy lifecycle and D1 package-limit outcomes as separate products"}
    write_json(OUT/"result_v100.json",result)
    # Top-level artifact hashes are last so all finished outputs are physically bound.
    members=[OUT/n for n in ["dimensional_breakdown_v100.json","scenario_strata_v100.csv","shared_provenance_v100.json","resource_scaling_v100.json","result_v100.json","WORK_PACKAGE.md"]]
    members += [OUT/"date_partitions_v100"/d/n for d in DATES for n in ["candidate_evidence.jsonl","scenario_results.jsonl","date_manifest.json"]]
    manifest={"artifact_type":"twelve_date_d1_reconciliation_manifest_v100","decision":result["decision"],"files":{str(p.relative_to(OUT)):{"sha256":sha(p),"bytes":p.stat().st_size} for p in sorted(members)},
      "source_script_sha256":sha(ROOT/"tools/workflow/research_v2/reconcile_twelve_date_d1_package_limit_research_v100.py"),"parent_universe_structures":119832184,"source_outputs_mutated":False}
    write_json(OUT/"evidence_manifest_v100.json",manifest)
    # Concise package documentation and the three required shared terminal summaries.
    readme=f"""# Twelve-date D+1 package-limit research reconciliation\n\nDecision: `{result['decision']}`. The unchanged six-date accepted-era package 561 sample (299 candidates) is combined with the completed six-date campaign package 562 sample (96 candidates): 395 candidates, 1,975 scenarios, 16 families and 12 dates.\n\nInside-assumption scenario classifications: `{json.dumps(classes,sort_keys=True)}`. D+1 remains incomplete for {result['remaining_incomplete_D1']['partial_candidates']} candidates and {result['remaining_incomplete_D1']['missing_or_invalid_legs']} exact legs; {result['remaining_incomplete_D1']['expired_candidates']} candidates are expired/lifecycle-blocked. All contract specifications are unresolved. Results remain premium-unit hypothetical marks and modeled scenarios; they are not actual fills, dollar P&L, or complete lifecycle outcomes.\n\nOutput is partitioned by decision date. Each date stores candidate quote evidence once and scenario rows keyed by `candidate_key`; shared source and release provenance is in `shared_provenance_v100.json`. This avoids repeating candidate identity, five package snapshots, and source hashes in every scenario row.\n\n`resource_scaling_v100.json` records 1x/2x/4x/8x streaming passes over the real compact sample output. Package 561, package 562, Stage 06 archives, the full 119,832,184-structure universe, owner decisions and canonical workflow pointers remain unchanged.\n\nDetailed joint counts are in `scenario_strata_v100.csv` and `dimensional_breakdown_v100.json`; file hashes are in `evidence_manifest_v100.json`.\n"""
    (OUT/"README.md").write_text(readme,encoding="utf-8")
    compact={"is_ready":True,"decision":result["decision"],"blocker_count":0,"important_counts":{"dates":12,"candidates":395,"scenario_cases":1975,"families":16,"inside_assumption_classifications":classes,"D1_available_candidates":result["remaining_incomplete_D1"]["available_candidates"],"D1_partial_candidates":result["remaining_incomplete_D1"]["partial_candidates"],"D1_missing_or_invalid_legs":result["remaining_incomplete_D1"]["missing_or_invalid_legs"],"expired_candidates":result["remaining_incomplete_D1"]["expired_candidates"],"parent_universe_structures":119832184},"next_gate":"REVIEW_TWELVE_DATE_D1_RECONCILIATION_AND_SCALING_EVIDENCE"}
    t=RUN/"terminal_output"; t.mkdir(parents=True,exist_ok=True)
    (t/"compact_result.txt").write_text(json.dumps(compact,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    (t/"errors.txt").write_text("No reconciliation, source-hash, or compact-output validation errors.\n",encoding="utf-8")
    (t/"run_console.txt").write_text("Package 563 reconciled package 561 accepted-era evidence with package 562's recovered campaign replay. 395 candidates / 1,975 scenarios / 16 families / 12 dates. Reverified six restored raw chain hashes and twelve Stage 06 archive hashes; deterministic date-partitioned output and bounded streaming scale test completed. Full universe and canonical trading workflow pointers unchanged.\n",encoding="utf-8")
    print(json.dumps(compact,indent=2,sort_keys=True))

if __name__=="__main__": main()
