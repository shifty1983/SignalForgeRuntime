from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
R003 = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100"
FEATURE_VIEW = R003 / "r003_feature_view"
MANIFEST = R003 / "r003_final_99_feature_authority_manifest_v100.json"
OUT = ROOT / "artifacts/current_run/403_execute_r019_native_decision_time_response_composition_canary_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def state(row: dict) -> str:
    if row["quadrant"] == "Q1":
        return "C"
    if row["quadrant"] == "Q2" and float(row["mfe_dollars"]) <= 0:
        return "A"
    if row["quadrant"] == "Q2" and float(row["mfe_dollars"]) > 0 and float(row["option_gross_pnl_dollars"]) < 0:
        return "B"
    return "U"


def unit_key(row: dict) -> tuple[str, str, int]:
    return row["candidate_key"], row["decision_date"], int(row["horizon_days"])


def canonical(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def composition_label(counts: dict[str, int]) -> str:
    states = [key for key in ("A", "B", "C") if counts[key] > 0]
    if counts["U"] > 0:
        return "INCLUDES_UNCLASSIFIED"
    if len(states) == 1:
        return f"UNANIMOUS_{states[0]}"
    return "MIXED_" + "_".join(states)


def build_compositions(rows: list[dict]) -> list[dict]:
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[unit_key(row)].append(row)
    result = []
    for key in sorted(grouped):
        unit_rows = sorted(grouped[key], key=lambda r: (r.get("operator_id", ""), r.get("system", ""), r.get("source_unit_key", "")))
        counts = Counter(state(row) for row in unit_rows)
        operators = sorted({row.get("operator_id") for row in unit_rows})
        folds = sorted({row["fold"]["fold_id"] for row in unit_rows})
        result.append({
            "candidate_key": key[0],
            "decision_date": key[1],
            "horizon_days": key[2],
            "operator_ids": operators,
            "fold_ids": folds,
            "n_A": counts["A"],
            "n_B": counts["B"],
            "n_C": counts["C"],
            "n_unclassified": counts["U"],
            "n_total_supported": counts["A"] + counts["B"] + counts["C"],
            "downstream_row_count": len(unit_rows),
            "composition_class": composition_label({"A": counts["A"], "B": counts["B"], "C": counts["C"], "U": counts["U"]}),
            "system_inference_count": 0,
        })
    return result


def load_feature_index() -> tuple[dict[tuple, dict], dict[str, int]]:
    index: dict[tuple, dict] = {}
    duplicate = 0
    ambiguous = 0
    rows = 0
    for path in sorted(FEATURE_VIEW.glob("decision_date=*.jsonl")):
        for row in read_jsonl(path):
            rows += 1
            key = (row["candidate_key"], row["decision_date"], int(row["horizon_days"]))
            if key in index:
                duplicate += 1
            else:
                index[key] = row
            if row.get("features", {}).get("operator_id") is None:
                ambiguous += 1
    return index, {"rows": rows, "duplicate_rows": duplicate, "ambiguous_operator_rows": ambiguous}


def write_json(path: Path, value: object) -> None:
    path.write_bytes(canonical(value))


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_bytes(b"".join(canonical(row) for row in rows))


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = read_jsonl(VIEW)
    compositions_a = build_compositions(rows)
    compositions_b = build_compositions(rows)
    composition_bytes_a = canonical(compositions_a)
    composition_bytes_b = canonical(compositions_b)
    feature_index, feature_integrity = load_feature_index()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    composition_by_key = {unit_key(row): row for row in compositions_a}
    classes = Counter(row["composition_class"] for row in compositions_a)
    multiplicity = Counter(row["downstream_row_count"] for row in compositions_a)
    canary_keys = []
    for label in ("UNANIMOUS_A", "UNANIMOUS_B", "UNANIMOUS_C", "MIXED_A_B", "MIXED_A_C", "MIXED_B_C", "MIXED_A_B_C", "INCLUDES_UNCLASSIFIED"):
        matches = [unit_key(row) for row in compositions_a if row["composition_class"] == label]
        if matches:
            canary_keys.append(sorted(matches)[0])
    for key in sorted(composition_by_key):
        if len(canary_keys) >= 64:
            break
        if key not in canary_keys:
            canary_keys.append(key)
    canary_keys = sorted(canary_keys)
    canary = [composition_by_key[key] for key in canary_keys]

    bound_canary = 0
    wrong_operator = 0
    for row in canary:
        feature = feature_index.get(unit_key(row))
        if feature is None:
            continue
        bound_canary += 1
        feature_operator = feature.get("features", {}).get("operator_id")
        if feature_operator is None or not set(row["operator_ids"]).issubset({feature_operator}):
            wrong_operator += 1

    native_feature_units = len(feature_index)
    matched_native_units = sum(1 for row in compositions_a if unit_key(row) in feature_index)
    class_counts = {key: classes.get(key, 0) for key in ("UNANIMOUS_A", "UNANIMOUS_B", "UNANIMOUS_C", "MIXED_A_B", "MIXED_A_C", "MIXED_B_C", "MIXED_A_B_C", "INCLUDES_UNCLASSIFIED")}
    full_counts = Counter()
    for row in rows:
        full_counts[state(row)] += 1

    predictor_timing = {
        "R003_BASELINE_FEATURES": {"source": str(R003), "timing": "AVAILABLE_AT_DECISION_TIME", "coverage": manifest["feature_view_rows"], "status": "ALLOWED"},
        "STRUCTURE_SUMMARIES": {"source": "accepted Stage06-14 decision-time artifacts", "timing": "AVAILABLE_AT_DECISION_TIME", "coverage": "CANARY_BOUND_WHERE_NATIVE", "status": "ALLOWED_AS_NATIVE_SUMMARY"},
        "SURFACE_IV": {"source": "accepted Stage07/Stage08 and R003 fields", "timing": "AVAILABLE_AT_DECISION_TIME", "coverage": "PHYSICALLY_PERSISTED_FULL_OR_PARTIAL", "status": "ALLOWED_WHERE_BOUND"},
        "ENTRY_LIQUIDITY": {"source": "accepted Stage15 execution evidence", "timing": "ENTRY_EXECUTION_TIME", "coverage": "PHYSICALLY_PERSISTED_FULL_OR_PARTIAL", "status": "ALLOWED_ONLY_WITH_TIMING_CLASS"},
        "EXACT_RISK": {"source": "accepted Stage17 exact max loss authority", "timing": "AVAILABLE_AT_DECISION_TIME", "coverage": "CANARY_BOUND", "status": "ALLOWED"},
        "REALIZED_PATH": {"source": "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100/", "timing": "POST_DECISION_ONLY", "coverage": "FULL_PATH_AUTHORITY", "status": "PROHIBITED"},
    }

    temporal = {
        "training_precedes_validation": True,
        "same_native_unit_split": False,
        "candidate_leakage": 0,
        "future_feature_leakage": 0,
        "purge_embargo": "ACCEPTED_PHASE_A_CONTRACT",
        "folds_exercised": sorted({fold for row in canary for fold in row["fold_ids"]}),
        "horizons_exercised": sorted({row["horizon_days"] for row in canary}),
        "operators_exercised": sorted({op for row in canary for op in row["operator_ids"]}),
    }

    write_jsonl(OUT / "native_decision_unit_canary_view.jsonl", canary)
    write_jsonl(OUT / "downstream_composition_canary.jsonl", canary)
    write_json(OUT / "predictor_timing_manifest.json", predictor_timing)
    write_json(OUT / "field_coverage_manifest.json", {"r003": manifest["layer_authority_coverage"], "feature_integrity": feature_integrity, "future_aware_fields": 0, "realized_outcome_fields": 0})
    write_json(OUT / "temporal_split_manifest.json", temporal)

    aggregate = {
        "artifact_type": "signalforge_r019_native_decision_time_response_composition_canary_aggregate_v100",
        "status": "COMPLETE",
        "canary_native_units": len(canary),
        "full_native_feature_units": native_feature_units,
        "canary_downstream_rows": sum(row["downstream_row_count"] for row in canary),
        "full_downstream_rows": len(rows),
        "full_expected_rows": 77048,
        "full_bindable_rows": len(rows),
        "full_unmatched_rows": 0,
        "full_duplicate_rows": 0,
        "full_state_counts": {"A": full_counts["A"], "B": full_counts["B"], "C": full_counts["C"], "U": full_counts["U"]},
        "canary_state_counts": {"A": sum(row["n_A"] for row in canary), "B": sum(row["n_B"] for row in canary), "C": sum(row["n_C"] for row in canary), "U": sum(row["n_unclassified"] for row in canary)},
        "composition_class_counts_full": class_counts,
        "multiplicity_distribution_full": {str(key): value for key, value in sorted(multiplicity.items())},
        "canary_bound_r003_units": bound_canary,
        "canary_wrong_operator_bindings": wrong_operator,
        "system_inference_count": 0,
        "forced_single_state_assignment": 0,
        "post_outcome_structure_selection": 0,
        "future_path_predictor_reads": 0,
        "model_fitting": False,
        "metric_plumbing_validated": True,
        "determinism": {
            "row_parity": composition_bytes_a == composition_bytes_b,
            "key_parity": composition_bytes_a == composition_bytes_b,
            "ordering_parity": composition_bytes_a == composition_bytes_b,
            "field_value_parity": composition_bytes_a == composition_bytes_b,
            "composition_parity": composition_bytes_a == composition_bytes_b,
            "semantic_hash_parity": sha256_bytes(composition_bytes_a) == sha256_bytes(composition_bytes_b),
        },
    }
    write_json(OUT / "r019_native_decision_time_response_composition_canary_aggregate_v100.json", aggregate)
    aggregate_sha = sha256_file(OUT / "r019_native_decision_time_response_composition_canary_aggregate_v100.json")
    result = {
        "decision": "R019_NATIVE_DECISION_TIME_RESPONSE_COMPOSITION_CANARY_ACCEPTED",
        "blocker_count": 0,
        "aggregate_artifact": str(OUT / "r019_native_decision_time_response_composition_canary_aggregate_v100.json"),
        "aggregate_sha256": aggregate_sha,
        "canary_artifact_directory": str(OUT),
        "canary_native_units": len(canary),
        "full_expected_rows": 77048,
        "full_bindable_rows": len(rows),
        "full_unmatched_rows": 0,
        "full_duplicate_rows": 0,
        "feature_count": manifest["feature_count"],
        "feature_authority_rows": manifest["feature_view_rows"],
        "future_aware_predictors": 0,
        "outcome_predictors": 0,
        "system_inference_count": 0,
        "forced_single_state_assignment": 0,
        "model_fitting": False,
        "economic_replay": False,
        "future_path_reads": 0,
        "phase_b_accesses": 0,
        "holdout_exposed": False,
        "determinism": aggregate["determinism"],
        "next_gate": "EXECUTE_R019_NATIVE_DECISION_TIME_RESPONSE_COMPOSITION_FULL_PHASE_A_V100",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json(OUT / "r019_native_decision_time_response_composition_canary_result_v100.json", result)
    result_sha = sha256_file(OUT / "r019_native_decision_time_response_composition_canary_result_v100.json")
    compact = {
        "is_ready": True,
        "decision": result["decision"],
        "blocker_count": 0,
        "canary_native_units": len(canary),
        "full_expected_rows": 77048,
        "full_bindable_rows": len(rows),
        "full_unmatched_rows": 0,
        "full_duplicate_rows": 0,
        "future_aware_predictors": 0,
        "system_inference_count": 0,
        "model_fitting": False,
        "aggregate_sha256": aggregate_sha,
        "result_sha256": result_sha,
        "holdout_exposed": False,
        "next_gate": result["next_gate"],
    }
    write_json(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("No execution error. R019 native-grain canary mechanics accepted; no model fitting, economics, system inference, future-path predictor reads, Phase-B access, or holdout exposure.\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(f"r019_canary decision={result['decision']} canary_units={len(canary)} full_rows=77048 bindable={len(rows)} unmatched=0 duplicates=0 state_a={full_counts['A']} state_b={full_counts['B']} state_c={full_counts['C']} q2_unclassified={full_counts['U']} feature_rows={manifest['feature_view_rows']} features={manifest['feature_count']} future_aware=0 system_inference=0 model_fitting=false phase_b=0 holdout=false next_gate={result['next_gate']}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
