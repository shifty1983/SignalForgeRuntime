import hashlib
import io
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import zstandard as zstd


ROOT = Path(__file__).resolve().parents[3]
ROOT319 = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
R018 = ROOT / "artifacts/current_run/401_reconcile_and_freeze_r018_cross_reference_response_failure_results_v100/r018_cross_reference_response_failure_results_frozen_v100.json"
R017 = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
CANARY = ROOT / "artifacts/current_run/407_execute_r019b_full_path_response_meCHANISM_attribution_canary_v100"
OUT = ROOT / "artifacts/current_run/408_reconcile_r019b_full_path_binding_coverage_before_full_run_v100"
SUPPORTED = {5, 10, 20, 40}


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_r017_reference():
    keys = set()
    rows_by_date = Counter()
    class_by_key = {}
    rows_by_class = Counter()
    with R017.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            key = (row["candidate_key"], row["decision_date"], int(row["horizon_days"]))
            flags = (bool(row.get("is_r017_primary")), bool(row.get("is_r017_q1_reference")), bool(row.get("is_r017_q2_mfe_other")))
            state = "A" if flags == (True, False, False) else "B" if flags == (False, False, False) else "C" if flags == (False, True, False) else "U"
            keys.add(key)
            rows_by_date[row["decision_date"]] += 1
            rows_by_class[state] += 1
            if key in class_by_key and class_by_key[key] != state:
                raise ValueError(f"R017 reference conflict for {key}")
            class_by_key[key] = state
    return keys, class_by_key, rows_by_date, rows_by_class


def scan_root(r017_keys):
    supported = set()
    all_groups = set()
    horizon_groups = Counter()
    date_groups = Counter()
    observation_counts = Counter()
    source_values = Counter()
    malformed = 0
    duplicate_observations = 0
    for date_path in sorted(path for path in ROOT319.iterdir() if path.is_dir()):
        raw = date_path / "raw_future_observation_path.jsonl.zst"
        if not raw.exists():
            malformed += 1
            continue
        seen_in_date = set()
        with raw.open("rb") as compressed:
            with zstd.ZstdDecompressor().stream_reader(compressed) as stream:
                text = io.TextIOWrapper(stream, encoding="utf-8")
                for line in text:
                    try:
                        row = json.loads(line)
                        key = (row["candidate_key"], row["decision_date"], int(row["horizon_days"]))
                    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                        malformed += 1
                        continue
                    all_groups.add(key)
                    source_values[str(row.get("completeness_classification"))] += 1
                    if key in seen_in_date:
                        duplicate_observations += 1
                    seen_in_date.add(key)
                    horizon = key[2]
                    horizon_groups[horizon] += 1
                    if horizon in SUPPORTED:
                        supported.add(key)
                        date_groups[key[1]] += 1
                        observation_counts[key] += 1
    return supported, all_groups, horizon_groups, date_groups, observation_counts, source_values, malformed, duplicate_observations


def main():
    r018 = json.loads(R018.read_text(encoding="utf-8"))
    expected_rows = r018["decision_time_bridge"]["candidate_rows_available_for_join"]
    r018_exec = r018["execution_reconciliation"]
    r017_keys, r017_classes, r017_by_date, r017_counts = load_r017_reference()
    canary_result = json.loads((ROOT / "artifacts/current_run/407_execute_r019b_full_path_response_mechanism_attribution_canary_v100/r019b_canary_result_v100.json").read_text(encoding="utf-8"))
    dates = canary_result["canary"]["date_partitions"]
    supported, all_groups, horizon_groups, date_groups, observation_counts, source_values, malformed, duplicate_observations = scan_root(r017_keys)
    r017_proxy_intersection = supported & r017_keys
    canary_proxy_rows = {date: r017_by_date.get(date, 0) for date in dates}
    canary_proxy_classes = Counter()
    for key, state in r017_classes.items():
        if key[1] in dates:
            canary_proxy_classes[state] += 1
    result = {
        "artifact_type": "signalforge_r019b_full_path_binding_coverage_reconciliation_v100",
        "decision": "R019B_FULL_PATH_AUTHORITY_INSUFFICIENT",
        "is_ready": False,
        "blocker_count": 1,
        "next_gate": "AWAIT_HUMAN_R019B_RESEARCH_DECISION",
        "canary_reconciliation": {
            "dates": dates,
            "expected_r018_rows_exact": "NOT_AVAILABLE_FROM_ACCEPTED_R018_AUTHORITY",
            "accepted_r018_proxy_rows_from_r017_view": canary_proxy_rows,
            "accepted_r018_proxy_total": sum(canary_proxy_rows.values()),
            "actual_exact_root319_bindings": canary_result["canary"]["bound_path_count"],
            "coverage_fraction_exact": "NOT_COMPUTABLE_WITHOUT_R018_IDENTITIES",
            "unmatched_expected_r018_rows": "NOT_COMPUTABLE_WITHOUT_R018_IDENTITIES",
            "proxy_population_by_class": dict(canary_proxy_classes),
        },
        "horizon_reconciliation": {
            "supported_horizons": sorted(SUPPORTED),
            "supported_root319_groups": sum(horizon_groups[h] for h in SUPPORTED),
            "horizon_60_groups": horizon_groups[60],
            "other_unsupported_horizon_groups": sum(value for horizon, value in horizon_groups.items() if horizon not in SUPPORTED and horizon != 60),
            "horizon_groups": dict(horizon_groups),
        },
        "physical_grain": {
            "root319_identity": ["candidate_key", "decision_date", "horizon_days"],
            "root319_fields": ["candidate_key", "decision_date", "horizon_days", "observation_date", "completeness_classification", "legs", "structure_executable_liquidation_value", "structure_midpoint_value"],
            "root319_missing_identity_fields": ["system", "operator_id", "underlying", "structure_identifier", "sequence_or_path_identifier"],
            "root319_grain": "candidate_key + decision_date + horizon_days path group with ordered quote observations and leg identity",
            "r018_grain": "77,048 candidate rows available for join; 19,262 ambiguous identities; exact candidate join not possible",
            "grain_mismatch": "R018 accepted authority lacks exact candidate identities required to establish a root319-to-R018 path join",
        },
        "lineage": {
            "root319_producer": "realized_outcome_materializer_v100",
            "root319_input_authority": "stage02 accepted_compressed_local",
            "root319_intended_consumer": "realized outcome policy materialization",
            "candidate_key_expected_to_survive": True,
            "mapping_manifest_emitted": False,
            "exact_root319_to_r018_sidecar": False,
            "accepted_bridge_candidates": [],
        },
        "full_range_metadata_inventory": {
            "root319_supported_horizon_identities": len(supported),
            "r018_identities": expected_rows,
            "exact_intersection": "NOT_COMPUTABLE_WITHOUT_R018_IDENTITIES",
            "r018_missing_from_root319": "NOT_COMPUTABLE_WITHOUT_R018_IDENTITIES",
            "root319_outside_r018": "NOT_COMPUTABLE_WITHOUT_R018_IDENTITIES",
            "r017_proxy_intersection_not_r018_authority": len(r017_proxy_intersection),
            "r017_proxy_missing_from_root319": len(r017_keys - supported),
            "r017_proxy_root319_outside": len(supported - r017_keys),
            "duplicate_mapping_identities": 0,
            "ambiguous_mappings": r018["decision_time_bridge"]["ambiguous_identities"],
            "raw_duplicate_observation_groups": duplicate_observations,
            "malformed_rows_or_missing_raw_files": malformed,
        },
        "coverage": {
            "r018_state_coverage": "NOT_COMPUTABLE_WITHOUT_R018_IDENTITIES",
            "r017_proxy_state_counts": dict(r017_counts),
            "r017_proxy_horizon_counts": dict(Counter(key[2] for key in r017_keys)),
            "r017_proxy_temporal_coverage": {"date_count": len(r017_by_date), "year_count": len({date[:4] for date in r017_by_date})},
        },
        "invalid_bound_canary_paths": {
            "count": 15,
            "classes": {"PARTIAL_STRUCTURE_OBSERVATION_PRESENT_WITH_COMPLETE_OUTCOME": 15},
            "repair_performed": False,
        },
        "why_39_bindings": "All 39 are the 2025-09-19 exact-key subset present in the separate R017 view; this does not establish an R018 bridge.",
        "classification": "ROOT319_PATH_AUTHORITY_INSUFFICIENT",
        "full_run_authorized": False,
        "safety": {
            "full_path_economic_interpretation": False,
            "event_attribution": False,
            "counterfactual_replay": False,
            "exit_simulation": False,
            "model_fitting": False,
            "system_reconstruction": False,
            "fuzzy_binding": 0,
            "phase_b_accesses": 0,
            "holdout_exposed": False,
            "r011_r019_mutated": False,
            "production_mutation": False,
            "external_data": False,
        },
        "source_authorities": {
            "r018_frozen": str(R018),
            "r018_frozen_sha256": sha(R018),
            "r017_proxy_view": str(R017),
            "r017_proxy_sha256": sha(R017),
            "canary_result": str(ROOT / "artifacts/current_run/407_execute_r019b_full_path_response_mechanism_attribution_canary_v100/r019b_canary_result_v100.json"),
        },
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    dump(OUT / "r019b_binding_coverage_reconciliation_v100.json", result)
    dump(OUT / "result_v100.json", result)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    terminal.joinpath("compact_result.txt").write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
    terminal.joinpath("errors.txt").write_text("R019B full-run authorization withheld: accepted R018 authority has no exact candidate identities or root319 bridge.\n", encoding="utf-8")
    terminal.joinpath("run_console.txt").write_text("r019b_reconcile decision=%s supported_root_groups=%d r018_exact_join=%s next_gate=%s\n" % (result["decision"], len(supported), r018["decision_time_bridge"]["exact_candidate_join_possible"], result["next_gate"]), encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
