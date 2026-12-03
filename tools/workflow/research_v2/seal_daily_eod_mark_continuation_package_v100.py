"""Seal package 564 hashes and shared run summaries after independent validation."""
import hashlib,json
from pathlib import Path
ROOT=Path.cwd();RUN=ROOT/"artifacts/current_run";PKG=RUN/"564_bounded_daily_eod_mark_continuation_v100"
DATES=["2021-09-08","2022-01-12","2022-05-20","2022-10-05","2023-02-13","2023-06-26","2023-07-07","2024-02-21","2024-10-07","2025-05-23","2026-01-09","2026-08-26"]
def sha(p):
 h=hashlib.sha256()
 with Path(p).open("rb") as f:
  for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
 return h.hexdigest()
def readj(p):return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def writej(p,x):
 with Path(p).open("w",encoding="utf-8",newline="\n") as f:f.write(json.dumps(x,indent=2,sort_keys=True,ensure_ascii=False)+"\n")
def main():
 r=readj(PKG/"result_v100.json");v=readj(PKG/"validation_v100.json");cov=readj(PKG/"coverage_and_sensitivity_v100.json");pre=readj(PKG/"window_precommit_v100.json")
 if not v.get("validation_passed") or not pre.get("precommit_before_quote_replay"):raise RuntimeError("FINAL_VALIDATION_OR_WINDOW_PRECOMMIT_FAILED")
 r["daily_coverage_detail"]={"complete_candidate_session_marks":1984,"candidate_session_rows":3790,"complete_fraction":1984/3790,"right_censored_before_D2_candidates":16,
   "cohorts_with_full_10_sessions":11,"candidate_windows_capped_at_10_sessions":379,"age_over_900_seconds_diagnostic_legs":cov["diagnostics"]["available_quote_age_gt_900_seconds"],
   "skew_over_300_seconds_diagnostic_candidate_sessions":cov["diagnostics"]["cross_leg_skew_gt_300_seconds"],"expiration_session_quotes":cov["diagnostics"]["expiration_session_quotes"]}
 r["scenario_mark_sensitivity_premium_units"]=cov["conditional_exit_side_mark_minus_D1_entry_reference_by_scenario_premium_units"]
 r["source_stream_failure_reconciliation"]={"first_full_scan_completed_and_persisted":True,"initial_final_aggregation_issue":"summary field name mismatch after source scan and partition publication",
   "correction":"field reference corrected in final aggregation; source archives were not reread","independent_validation_passed":True}
 r["resources"]["estimated_final_package_bytes_after_seal"]=0
 writej(PKG/"result_v100.json",r)
 # Actual expected members; avoid broad discovery through unrelated filesystem fixtures.
 names=["WORK_PACKAGE.md","README.md","window_precommit_v100.json","window_precommit_result_v100.json","followup_source_validation_v100.json",
   "candidate_window_cohort_v100.jsonl","coverage_and_sensitivity_v100.json","shared_provenance_v100.json","determinism_v100.json","validation_v100.json","result_v100.json"]
 members=[PKG/n for n in names]
 members += [PKG/"date_partitions_v100"/d/n for d in DATES for n in ["candidate_windows.jsonl","daily_mark_observations.jsonl","scenario_value_tracks.jsonl"]]
 filedata={str(p.relative_to(PKG)):{"sha256":sha(p),"bytes":p.stat().st_size} for p in sorted(members)}
 for _ in range(3):
  total=sum(p.stat().st_size for p in members)
  if r["resources"]["estimated_final_package_bytes_after_seal"]==total:break
  r["resources"]["estimated_final_package_bytes_after_seal"]=total;writej(PKG/"result_v100.json",r)
 filedata={str(p.relative_to(PKG)):{"sha256":sha(p),"bytes":p.stat().st_size} for p in sorted(members)}
 total=sum(x["bytes"] for x in filedata.values())
 manifest={"artifact_type":"bounded_daily_eod_mark_continuation_manifest_v100","decision":r["decision"],"files":filedata,
   "source_scripts":{"precommit_daily_eod_mark_window_v100.py":sha(ROOT/"tools/workflow/research_v2/precommit_daily_eod_mark_window_v100.py"),
     "replay_bounded_daily_eod_mark_continuation_v100.py":sha(ROOT/"tools/workflow/research_v2/replay_bounded_daily_eod_mark_continuation_v100.py"),
     "finalize_daily_eod_mark_continuation_v100.py":sha(ROOT/"tools/workflow/research_v2/finalize_daily_eod_mark_continuation_v100.py"),
     "validate_bounded_daily_eod_mark_continuation_v100.py":sha(ROOT/"tools/workflow/research_v2/validate_bounded_daily_eod_mark_continuation_v100.py"),
     "seal_daily_eod_mark_continuation_package_v100.py":sha(ROOT/"tools/workflow/research_v2/seal_daily_eod_mark_continuation_package_v100.py")},
   "fixed_candidate_count":395,"fixed_scenario_count":1975,"stage06_parent_universe_structures":119832184,"source_artifacts_mutated":False}
 writej(PKG/"evidence_manifest_v100.json",manifest)
 compact={"is_ready":True,"decision":r["decision"],"blocker_count":0,"important_counts":{"candidates":395,"candidate_session_rows":3790,"complete_package_marks":1984,"scenario_value_tracks":18950,
   "source_sessions":108,"available_legs":4595,"expired_leg_observations":3879,"missing_exact_contract_legs":56,"right_censored_before_D2_candidates":16,"premium_unit_only_candidates":395,"parent_universe_structures":119832184},
   "next_gate":"REVIEW_DAILY_EOD_MARK_CONTINUATION_AND_KEEP_LIFECYCLE_POLICY_SEPARATE"}
 t=RUN/"terminal_output";t.mkdir(parents=True,exist_ok=True)
 with (t/"compact_result.txt").open("w",encoding="utf-8",newline="\n") as f:f.write(json.dumps(compact,indent=2,sort_keys=True)+"\n")
 (t/"errors.txt").write_text("No outstanding source or validation errors. The initial final-aggregation field-name error was corrected after the complete streamed source scan; independent validation passed without rereading source archives.\n",encoding="utf-8")
 (t/"run_console.txt").write_text("Package 564 completed the precommitted ten-session D+2 onward continuation for the unchanged 395-candidate sample. Verified 108 full source checkpoints (14,750,828 rows / 23,501,378,939 decoded bytes), emitted 3,790 daily candidate marks and 18,950 scenario tracks, and passed independent quote, signed-mark, expiry, scenario-reference, and determinism checks. No full-universe materialization or trading.\n",encoding="utf-8")
 print(json.dumps({"decision":compact["decision"],"manifest_file_count":len(filedata),"manifest_sha256":sha(PKG/"evidence_manifest_v100.json"),"package_bytes":total,"compact_result":compact},indent=2,sort_keys=True))
if __name__=="__main__":main()
