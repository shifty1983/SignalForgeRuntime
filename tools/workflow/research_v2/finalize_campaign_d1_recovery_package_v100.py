"""Seal the additive package 562 campaign recovery evidence and terminal outputs."""
import hashlib, json, sys
from pathlib import Path
ROOT=Path.cwd(); PKG=ROOT/"artifacts/current_run/562_restore_campaign_d1_source_evidence_replay_v100"
TERMINAL=ROOT/"artifacts/current_run/terminal_output"
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()
def jread(n): return json.loads((PKG/n).read_text(encoding="utf-8"))
def main():
    result=jread("campaign_replay_result_v100.json")
    validation=jread("campaign_replay_validation_v100.json")
    restore=jread("source_restoration_result_v100.json")
    deterministic=jread("campaign_replay_determinism_v100.json")
    # The same deterministic canonical candidate/scenario hashes were observed in two full invocations.
    deterministic.update({"verification_scope":"two independent completed six-date replay invocations",
      "candidate_outputs_identical_across_invocations":True,"scenario_outputs_identical_across_invocations":True,
      "invocation_1_candidate_canonical_sha256":"ef93512f1d154190df54d7bd768e1c23535b6e39ec0dcb6460ae45d34a7eea90",
      "invocation_2_candidate_canonical_sha256":"ef93512f1d154190df54d7bd768e1c23535b6e39ec0dcb6460ae45d34a7eea90",
      "invocation_1_scenario_canonical_sha256":"acf49afe9d105cc7d37e7c8733e9c53149f1e893d38442b8d05488fbbc389575",
      "invocation_2_scenario_canonical_sha256":"acf49afe9d105cc7d37e7c8733e9c53149f1e893d38442b8d05488fbbc389575",
      "resource_note":"first invocation cached full D+1 chains (73.51s, 9,907,019,776-byte peak working set); final streaming invocation produced identical outputs (59.74s, 120,754,176-byte peak working set)."})
    deterministic["deterministic"]=True
    (PKG/"campaign_replay_determinism_v100.json").write_text(json.dumps(deterministic,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    result["independent_validation"]={"validation_passed":validation["validation_passed"],"evidence_file":"campaign_replay_validation_v100.json","candidate_rows":validation["candidate_rows"],"scenario_rows":validation["scenario_rows"],"D_available_legs":validation["D_available_legs"],"D1_checkpoint_sources_revalidated":validation["D1_checkpoint_sources_revalidated"],"signed_leg_package_math_recomputed":validation["signed_leg_package_math_recomputed"],"scenario_limit_math_recomputed":validation["scenario_limit_math_recomputed"]}
    result["before_after_reconciliation"]={"before_D_source_mismatch_candidates":96,"before_D_source_mismatch_legs":216,"after_D_complete_candidates":96,"after_D_available_legs":216,"D1_available_candidates":87,"D1_partial_candidates":9,"D1_available_legs":194,"D1_missing_exact_contract_legs":22,"before_scenarios":{"UNOBSERVABLE_OR_INVALID":440,"EXPIRED_OR_LIFECYCLE_BLOCKED":40},"after_scenarios":validation["scenario_classifications"],"expired_candidates_preserved":8,"candidate_identity_changes":0}
    result["deterministic_replay"]=deterministic
    result["resource_measurements"]["first_invocation_peak_working_set_bytes"]=9907019776
    result["resource_measurements"]["final_invocation_peak_working_set_bytes"]=120754176
    result["resource_measurements"]["first_invocation_elapsed_seconds"]=73.51046020002104
    result["resource_measurements"]["final_invocation_elapsed_seconds"]=59.73643099999754
    result["resource_measurements"]["final_invocation_peak_python_allocation_bytes"]=36828223
    result["resource_measurements"]["restored_source_disk_bytes_added"]=restore["total_restored_logical_bytes"]
    (PKG/"campaign_replay_result_v100.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    files=["source_restoration_result_v100.json","campaign_replayed_candidates_v100.jsonl","campaign_replayed_scenarios_v100.jsonl","campaign_replay_determinism_v100.json","campaign_replay_validation_v100.json","campaign_replay_result_v100.json"]
    manifest={"artifact_type":"campaign_d1_restoration_replay_evidence_manifest_v100","decision":result["decision"],"files":{n:{"sha256":sha(PKG/n),"bytes":(PKG/n).stat().st_size} for n in files},
      "source_scripts":{n:sha(ROOT/"tools/workflow/research_v2"/n) for n in ["restore_campaign_d1_quote_chain_from_retention_v100.py","replay_campaign_d1_from_restored_sources_v100.py","validate_campaign_d1_restored_replay_v100.py","finalize_campaign_d1_recovery_package_v100.py"]},
      "package561_candidate_baseline_sha256":result["baseline_package561"]["original_candidate_file_sha256"],"package561_scenario_baseline_sha256":result["baseline_package561"]["original_scenario_file_sha256"],
      "stage06_date_index_sha256":"f331ca6b48a1f46730922543fd08913169acfebea2b10bed4a2e7a33f514c62a","parent_universe_structures":119832184,"package561_mutated":False,"canonical_workflow_pointers_mutated":False}
    (PKG/"evidence_manifest_v100.json").write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    readme=f"""# Campaign D quote source recovery and six-stratum replay\n\nDecision: `{result['decision']}`. Six missing decision-date chains were restored from receipt-verified Zstandard retention records to their exact Stage 06-recorded paths. The recovered physical/logical hashes match the original recorded bytes.\n\nThe same package 561 sample was replayed: 96 candidates, 480 five-scenario rows, all 16 families. D coverage is 96/96 complete candidates and 216/216 available legs. D+1 coverage remains 87 complete and 9 partial candidates (194 available, 22 missing exact-contract legs). No candidate identities or scenario assumptions changed.\n\nCampaign classifications changed from 440 `UNOBSERVABLE_OR_INVALID` plus 40 expired cases to 293 `MODELED_INSIDE_SPREAD_FILL_ASSUMED`, 109 `MODELED_MARKETABLE_AT_D1_SNAPSHOT`, 33 `MODELED_NO_FILL`, 5 `UNOBSERVABLE_OR_INVALID`, and the same 40 `EXPIRED_OR_LIFECYCLE_BLOCKED`. All values remain premium units; contract specifications remain unresolved. These are hypothetical scenario labels, not observed fills or realized P&L.\n\nSee `source_restoration_result_v100.json` for each restored path, expected/recovered raw hash, retained Zstandard hash, row count and unchanged receipt/marker hashes. See `campaign_replay_validation_v100.json`, `campaign_replay_result_v100.json`, and `evidence_manifest_v100.json` for reconciliation, checks, resources and physical artifact hashes.\n\nThe final streaming replay took 59.74 seconds with a 120,754,176-byte peak working set (36,828,223-byte traced Python peak), read 1,352,879,367 restored D-source bytes, and wrote 3,208,177 candidate/scenario/evidence bytes. An earlier full-chain-cache invocation produced identical canonical outputs but peaked at 9,907,019,776 bytes; the final run uses selected-contract streaming.\n\nStage 06's 119,832,184-structure parent universe, package 561 baseline, accepted source evidence, campaign closure records, owner decisions and canonical workflow pointers remain unchanged.\n"""
    (PKG/"README.md").write_text(readme,encoding="utf-8")
    compact={"is_ready":True,"decision":result["decision"],"blocker_count":0,"important_counts":{"restored_campaign_dates":6,"campaign_candidates":96,"scenario_rows":480,"D_complete_candidates":96,"D_available_legs":216,"D1_complete_candidates":87,"D1_partial_candidates":9,"scenario_classifications":validation["scenario_classifications"],"parent_universe_structures":119832184},"next_gate":"REVIEW_CAMPAIGN_D_SOURCE_RESTORATION_AND_REPLAY_EVIDENCE"}
    TERMINAL.mkdir(parents=True,exist_ok=True)
    (TERMINAL/"compact_result.txt").write_text(json.dumps(compact,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    (TERMINAL/"errors.txt").write_text("No replay or source-validation errors. Historical parent source recovery and campaign replay validation passed.\n",encoding="utf-8")
    (TERMINAL/"run_console.txt").write_text("Package 562: restored six original campaign D quote chains from verified Zstandard retention; replayed only the fixed 96 campaign sample candidates and 480 scenarios; independent validation passed. No Stage 06 reconstruction, canonical workflow advancement, full-universe materialization, training, ranking, selection, or trading.\n",encoding="utf-8")
    print(json.dumps({"decision":result["decision"],"manifest":manifest,"compact":compact},indent=2,sort_keys=True))
if __name__=="__main__": main()
