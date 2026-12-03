"""Freeze the D+2 onward observation window and source identities before replay."""
from __future__ import annotations
import datetime as dt, hashlib, json, sys, time
from pathlib import Path
sys.path.insert(0,str(Path.cwd())); sys.path.insert(0,str(Path.cwd()/"src"))
from tools.workflow.research_v2 import run_date_stratified_d1_package_limit_research_v100 as base

ROOT=Path.cwd(); P563=ROOT/"artifacts/current_run/563_reconcile_twelve_date_d1_research_v100"
OUT=ROOT/"artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100"
SPEC=OUT/"window_precommit_v100.json"; MAX_SESSIONS=10
def readj(p): return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def sha(p): return base.sha_file(Path(p))
def canon_sha(values): return hashlib.sha256((json.dumps(values,sort_keys=True,separators=(",",":"),ensure_ascii=False)+"\n").encode()).hexdigest()
def main():
    if SPEC.exists(): raise RuntimeError("WINDOW_PRECOMMIT_EXISTS_NO_REPLACE")
    start=time.perf_counter()
    m563=readj(P563/"evidence_manifest_v100.json")
    for rel,item in m563["files"].items():
        if sha(P563/rel)!=item["sha256"]: raise RuntimeError("PACKAGE563_EVIDENCE_HASH_MISMATCH:"+rel)
    validation=readj(P563/"combined_validation_v100.json")
    if not validation.get("validation_passed"): raise RuntimeError("PACKAGE563_VALIDATION_NOT_PASSED")
    candidates=[]; scenarios=[]
    for date_dir in sorted((P563/"date_partitions_v100").iterdir()):
        if not date_dir.is_dir(): continue
        with (date_dir/"candidate_evidence.jsonl").open(encoding="utf-8") as f:
            candidates.extend(json.loads(line) for line in f if line.strip())
        with (date_dir/"scenario_results.jsonl").open(encoding="utf-8") as f:
            scenarios.extend(json.loads(line) for line in f if line.strip())
    if len(candidates)!=395 or len(scenarios)!=1975: raise RuntimeError("PACKAGE563_SAMPLE_GRAIN_MISMATCH")
    owner=base.verified_owner_preconditions()
    sessions=base.supported_sessions(); ix={d:i for i,d in enumerate(sessions)}
    bydate={}; needed=set()
    for c in candidates:
        ident=c["candidate_identity"]; d=ident["decision_date"]; d1=ident["D_plus_1_session"]
        if d1 not in ix or d1<=d: raise RuntimeError("D1_SESSION_MAPPING_INVALID:"+d)
        expected_next=base.next_session(d,sessions)
        if expected_next!=d1: raise RuntimeError("PACKAGE563_D1_SESSION_DIFFERS_FROM_SUPPORTED_CALENDAR:"+d)
        obs=sessions[ix[d1]+1:ix[d1]+1+MAX_SESSIONS]
        bydate[d]={"decision_date":d,"era":ident["era"],"D_plus_1_session":d1,"first_observation_session":obs[0] if obs else None,
          "observation_sessions":obs,"planned_session_count":MAX_SESSIONS,"supported_session_count":len(obs),
          "censoring":"RIGHT_CENSORED_BEFORE_D_PLUS_2_NO_LATER_SUPPORTED_CHECKPOINT" if not obs else "RIGHT_CENSORED_AT_FIXED_TEN_SESSION_CAP" if len(obs)==MAX_SESSIONS else "RIGHT_CENSORED_AT_LAST_SUPPORTED_CHECKPOINT"}
        needed.update(obs)
    if len(bydate)!=12: raise RuntimeError("DECISION_DATE_COUNT_INVALID")
    # Bind checkpoint source bytes and completion markers before any quote rows are read.
    source_manifest={}; compressed_total=0
    for session in sorted(needed):
        root=ROOT/base.CHECKPOINTS/session; archive=root/"historical_option_chain.jsonl.zst"; marker=root/"02_HISTORICAL_OPTION_CHAIN.COMPLETE.json"
        if not archive.is_file() or not marker.is_file(): raise RuntimeError("PLANNED_SESSION_SOURCE_OR_MARKER_MISSING:"+session)
        marker_obj=readj(marker)
        if marker_obj.get("decision_date")!=session or int(marker_obj.get("duplicate_identities",0))!=0:
            raise RuntimeError("PLANNED_SESSION_MARKER_IDENTITY_OR_DUPLICATES_INVALID:"+session)
        ah=sha(archive); mh=sha(marker); size=archive.stat().st_size; compressed_total+=size
        source_manifest[session]={"session":session,"archive_path":str(archive),"archive_physical_sha256":ah,"archive_compressed_bytes":size,
          "completion_marker_path":str(marker),"completion_marker_physical_sha256":mh,"marker_decoded_output_sha256":marker_obj.get("output_sha256"),
          "marker_canonical_chain_rows":marker_obj.get("canonical_chain_rows"),"marker_duplicate_identities":marker_obj.get("duplicate_identities")}
    spec={"artifact_type":"d1_eod_mark_continuation_window_precommit_v100","precommit_created_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
      "precommit_before_quote_replay":True,"observation_window":{"max_supported_sessions_per_decision_date":MAX_SESSIONS,
        "start_rule":"first supported source-calendar option-chain checkpoint strictly after candidate mapped D+1 session (D+2)",
        "end_rule":"include the first 10 consecutive later supported checkpoint sessions; if fewer exist, use all and retain right censoring",
        "price_cutoff_local":"15:45:00 America/New_York on each observation session","quote_eligibility":"exact contract and exact observation session; timestamp <= session cutoff; valid finite bid/ask; no common-timestamp requirement",
        "quote_age_900s_and_cross_leg_skew_300s":"descriptive flags only; do not exclude daily marks",
        "after_expiration":"EXPIRED_NO_SETTLEMENT; no quote, settlement, exercise, assignment or forward-fill value is invented",
        "expiration_session":"attempt exact-session quote through 15:45 ET; retain expiration-session flag"},
      "fixed_sample":{"candidate_count":395,"candidate_key_set_sha256":canon_sha(sorted(x["candidate_identity"]["candidate_key"] for x in candidates)),
        "scenario_count":1975,"candidate_scenario_key_set_sha256":canon_sha(sorted(x["candidate_key"]+"|"+x["scenario"] for x in scenarios)),
        "candidate_source":"package563/date_partitions_v100/*/candidate_evidence.jsonl","scenario_source":"package563/date_partitions_v100/*/scenario_results.jsonl",
        "package563_evidence_manifest_sha256":sha(P563/"evidence_manifest_v100.json"),"package563_result_sha256":sha(P563/"result_v100.json")},
      "accepted_owner_releases_reverified":owner,"decision_date_windows":bydate,"unique_followup_session_count":len(needed),
      "followup_session_source_bindings":source_manifest,"total_compressed_checkpoint_bytes":compressed_total,
      "latest_supported_checkpoint_session":sessions[-1],"supported_session_calendar_count":len(sessions),
      "forbidden_scope":{"candidate_resampling":False,"stage06_rebuild":False,"full_universe_materialization":False,"expectancy_training":False,"ranking":False,"portfolio_selection":False,"orders_or_trading":False}}
    SPEC.parent.mkdir(parents=True,exist_ok=True)
    with SPEC.open("x",encoding="utf-8",newline="\n") as f:f.write(json.dumps(spec,indent=2,sort_keys=True,ensure_ascii=False)+"\n")
    result={"decision":"D_PLUS_2_ONWARD_WINDOW_PRECOMMITTED","is_ready":True,"blocker_count":0,"candidate_count":395,"scenario_count":1975,
      "decision_dates":12,"unique_followup_sessions":len(needed),"latest_supported_checkpoint":sessions[-1],"sessions_with_full_10_window":sum(len(x["observation_sessions"])==10 for x in bydate.values()),
      "dates_right_censored_before_D2":sum(not x["observation_sessions"] for x in bydate.values()),"compressed_checkpoint_bytes_prehashed":compressed_total,
      "elapsed_seconds":time.perf_counter()-start,"window_spec_path":str(SPEC),"window_spec_sha256":sha(SPEC),"quote_rows_read":0,
      "next_action":"EXECUTE_PRECOMMITTED_STREAMING_REPLAY"}
    with (OUT/"window_precommit_result_v100.json").open("x",encoding="utf-8",newline="\n") as f:f.write(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print(json.dumps(result,indent=2,sort_keys=True))
if __name__=="__main__": main()
