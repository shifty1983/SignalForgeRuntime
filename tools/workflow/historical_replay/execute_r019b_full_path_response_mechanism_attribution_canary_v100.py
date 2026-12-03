import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import zstandard as zstd


ROOT = Path(__file__).resolve().parents[3]
AUTHORITY = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
DESIGN = ROOT / "artifacts/current_run/406_design_r019b_full_path_response_mechanism_attribution_v100/r019b_full_path_response_mechanism_attribution_design_v100.json"
R017 = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
OUT = ROOT / "artifacts/current_run/407_execute_r019b_full_path_response_mechanism_attribution_canary_v100"
HORIZONS = {5, 10, 20, 40}
SOURCE_HORIZONS = {5, 10, 20, 40, 60}
EXPECTED_CLASSES = {"COMPLETE_PATH", "RIGHT_CENSORED_PATH", "SPARSE_PATH", "INVALID_PATH", "UNBINDABLE_PATH"}


def sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha_file(path):
    return sha_bytes(path.read_bytes())


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def parse_timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def classify_row(row):
    flags = (
        bool(row.get("is_r017_primary")),
        bool(row.get("is_r017_q1_reference")),
        bool(row.get("is_r017_q2_mfe_other")),
    )
    if flags == (True, False, False):
        return "A"
    if flags == (False, False, False):
        return "B"
    if flags == (False, True, False):
        return "C"
    if flags == (False, False, True):
        return "U"
    raise ValueError(f"conflicting R017 population flags: {flags}")


def load_state_authority():
    state_map = {}
    row_counts = Counter()
    duplicate_rows = 0
    with R017.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            key = (row["candidate_key"], row["decision_date"], int(row["horizon_days"]))
            state = classify_row(row)
            prior = state_map.get(key)
            if prior is not None and prior != state:
                raise ValueError(f"conflicting state authority for {key}: {prior} vs {state}")
            if prior is not None:
                duplicate_rows += 1
            state_map[key] = state
            row_counts[state] += 1
    return state_map, row_counts, duplicate_rows


def selected_dates():
    dates = sorted(path.name for path in AUTHORITY.iterdir() if path.is_dir())
    if len(dates) != 1269:
        raise ValueError(f"expected 1269 date partitions, found {len(dates)}")
    positions = [round(i * (len(dates) - 1) / 11) for i in range(12)]
    return [dates[position] for position in positions]


def source_class(value):
    mapping = {
        "COMPLETE_OUTCOME": "COMPLETE_PATH",
        "RIGHT_CENSORED": "RIGHT_CENSORED_PATH",
        "MISSING_FUTURE_MARKET_DATA": "SPARSE_PATH",
        "PARTIAL_STRUCTURE_OBSERVATION": "SPARSE_PATH",
        "CONTRACT_IDENTITY_UNRESOLVED": "UNBINDABLE_PATH",
    }
    return mapping.get(value, "INVALID_PATH")


def read_canary(state_map, dates):
    rows = []
    source_values = Counter()
    counters = Counter()
    state_counts = Counter()
    horizon_counts = Counter()
    date_counts = Counter()
    binding_keys = set()
    errors = []
    path_groups = {}

    for date in dates:
        raw_path = AUTHORITY / date / "raw_future_observation_path.jsonl.zst"
        if not raw_path.exists():
            errors.append(f"missing raw path: {raw_path}")
            continue
        with raw_path.open("rb") as compressed:
            with zstd.ZstdDecompressor().stream_reader(compressed) as stream:
                import io
                text = io.TextIOWrapper(stream, encoding="utf-8")
                for line_number, line in enumerate(text, 1):
                    try:
                        observation = json.loads(line)
                        candidate = observation["candidate_key"]
                        observation_date = observation["decision_date"]
                        horizon = int(observation["horizon_days"])
                    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                        errors.append(f"{date}:{line_number}: malformed observation: {exc}")
                        continue
                    key = (candidate, observation_date, horizon)
                    if observation_date != date:
                        errors.append(f"{date}:{line_number}: decision date mismatch {observation_date}")
                    if horizon not in SOURCE_HORIZONS:
                        errors.append(f"{date}:{line_number}: unsupported horizon {horizon}")
                    elif horizon == 60:
                        counters["unsupported_horizon_60_observations"] += 1
                    state = state_map.get(key)
                    if state is None:
                        counters["unbound_observations"] += 1
                    else:
                        binding_keys.add(key)
                        state_counts[state] += 1
                    source = observation.get("completeness_classification")
                    source_values[str(source)] += 1
                    group = path_groups.setdefault(key, {"observations": [], "source": set(), "raw_rows": 0})
                    group["raw_rows"] += 1
                    group["source"].add(str(source))
                    timestamps = []
                    for leg in observation.get("legs") or []:
                        stamp = leg.get("timestamp")
                        parsed = parse_timestamp(stamp)
                        if parsed is None:
                            counters["invalid_leg_timestamps"] += 1
                        else:
                            timestamps.append(parsed)
                    top_stamp = parse_timestamp(observation.get("observation_date"))
                    if top_stamp is None:
                        counters["invalid_observation_timestamps"] += 1
                    group["observations"].append({
                        "timestamp": observation.get("observation_date"),
                        "parsed_timestamp": top_stamp,
                        "leg_timestamps": timestamps,
                        "has_legs": bool(observation.get("legs")),
                        "leg_count": len(observation.get("legs") or []),
                        "has_underlying": any(name in observation for name in ("underlying", "underlying_price", "underlying_observation")),
                        "has_option_value": observation.get("structure_executable_liquidation_value") is not None,
                    })

    for key in sorted(path_groups):
        group = path_groups[key]
        observations = group["observations"]
        dates_seen = [x["parsed_timestamp"] for x in observations if x["parsed_timestamp"] is not None]
        timestamps = [x.isoformat() for x in dates_seen]
        unique_timestamps = set(timestamps)
        monotonic = dates_seen == sorted(dates_seen)
        duplicate_timestamps = len(timestamps) - len(unique_timestamps)
        raw_sources = sorted(group["source"])
        normalized = []
        if dates_seen:
            start = dates_seen[0]
            end = dates_seen[-1]
            span = (end - start).total_seconds()
            for item in observations:
                stamp = item["parsed_timestamp"]
                if stamp is None:
                    continue
                fraction = 0.0 if span <= 0 else (stamp - start).total_seconds() / span
                fraction = min(1.0, max(0.0, fraction))
                normalized.append("0-25%" if fraction < 0.25 else "25-50%" if fraction < 0.50 else "50-75%" if fraction < 0.75 else "75-100%")
        state = state_map.get(key)
        mapped_class = source_class(raw_sources[0]) if len(raw_sources) == 1 else "INVALID_PATH"
        if state is None:
            mapped_class = "UNBINDABLE_PATH"
        elif not observations or not monotonic or any(not x["has_legs"] for x in observations):
            mapped_class = "INVALID_PATH"
        counters["paths"] += 1
        counters[f"path_class:{mapped_class}"] += 1
        counters["duplicate_timestamps"] += duplicate_timestamps
        if not monotonic:
            counters["non_monotonic_paths"] += 1
        if state is not None:
            horizon_counts[key[2]] += 1
            date_counts[key[1]] += 1
        row = {
            "candidate_key": key[0],
            "decision_date": key[1],
            "horizon_days": key[2],
            "state": state,
            "raw_rows": group["raw_rows"],
            "source_completeness_values": raw_sources,
            "normalized_path_class": mapped_class,
            "observation_count": len(observations),
            "first_observation_timestamp": timestamps[0] if timestamps else None,
            "last_observation_timestamp": timestamps[-1] if timestamps else None,
            "timestamp_monotonic": monotonic,
            "duplicate_timestamp_count": duplicate_timestamps,
            "option_leg_observations_present": all(x["has_legs"] for x in observations),
            "option_value_observations_present": all(x["has_option_value"] for x in observations),
            "underlying_observations_present": any(x["has_underlying"] for x in observations),
            "underlying_synchronization": "UNSUPPORTED_PHYSICALLY_ABSENT",
            "operator_identity": "UNSUPPORTED_PHYSICALLY_ABSENT",
            "normalized_time_bins": dict(Counter(normalized)),
        }
        rows.append(row)
    rows.sort(key=lambda item: (item["decision_date"], item["candidate_key"], item["horizon_days"]))
    return rows, source_values, counters, state_counts, horizon_counts, date_counts, binding_keys, errors


def main():
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    if design["binding_contract"]["exact_binding_keys"] != ["candidate_key", "decision_date", "horizon_days"]:
        raise ValueError("design binding contract changed")
    state_map, authority_counts, duplicate_rows = load_state_authority()
    dates = selected_dates()
    first = read_canary(state_map, dates)
    second = read_canary(state_map, dates)
    rows, source_values, counters, state_counts, horizon_counts, date_counts, binding_keys, errors = first
    rows2, source_values2, counters2, state_counts2, horizon_counts2, date_counts2, binding_keys2, errors2 = second
    event_hash = sha_bytes(canonical(rows))
    event_hash2 = sha_bytes(canonical(rows2))
    parity = {
        "identity_parity": rows == rows2,
        "event_parity": event_hash == event_hash2,
        "row_count_parity": len(rows) == len(rows2),
        "order_parity": [r["candidate_key"] for r in rows] == [r["candidate_key"] for r in rows2],
        "value_parity": rows == rows2,
        "normalized_assignment_parity": rows == rows2,
        "semantic_hash_parity": event_hash == event_hash2,
    }
    if not all(parity.values()) or errors != errors2:
        raise ValueError("determinism parity failed")
    class_counts = Counter(row["normalized_path_class"] for row in rows)
    state_path_counts = Counter(row["state"] for row in rows)
    normalized_bins = Counter()
    for row in rows:
        normalized_bins.update(row["normalized_time_bins"])
    result = {
        "artifact_type": "signalforge_r019b_full_path_response_mechanism_attribution_canary_v100",
        "decision": "R019B_FULL_PATH_RESPONSE_MECHANISM_ATTRIBUTION_CANARY_ACCEPTED" if not errors else "R019B_FULL_PATH_RESPONSE_MECHANISM_ATTRIBUTION_CANARY_BLOCKED",
        "is_ready": not errors,
        "blocker_count": len(errors),
        "next_gate": "EXECUTE_R019B_FULL_PATH_RESPONSE_MECHANISM_ATTRIBUTION_FULL_PHASE_A_V100" if not errors else "RECONCILE_R019B_CANARY_BINDING_DEFECT",
        "authority": {
            "root": str(AUTHORITY),
            "root_number": 319,
            "date_partitions": 1269,
            "expected_bindable_paths": 77048,
            "r017_authority": str(R017),
            "r017_authority_sha256": sha_file(R017),
            "r017_row_counts": dict(authority_counts),
            "r017_distinct_binding_keys": len(state_map),
            "r017_duplicate_rows_by_binding_key": duplicate_rows,
        },
        "canary": {
            "date_partitions": dates,
            "date_partition_count": len(dates),
            "path_count": len(rows),
            "bound_path_count": sum(1 for row in rows if row["state"] is not None),
            "state_path_counts": {str(key) if key is not None else "UNBOUND": value for key, value in state_path_counts.items()},
            "completeness_counts": dict(class_counts),
            "source_completeness_values": dict(source_values),
            "horizon_path_counts": dict(horizon_counts),
            "unsupported_horizon_60_observations": counters["unsupported_horizon_60_observations"],
            "date_path_counts": dict(date_counts),
            "normalized_time_bin_counts": dict(normalized_bins),
            "unbound_observations": counters["unbound_observations"],
            "non_monotonic_paths": counters["non_monotonic_paths"],
            "duplicate_timestamps": counters["duplicate_timestamps"],
            "invalid_leg_timestamps": counters["invalid_leg_timestamps"],
            "invalid_observation_timestamps": counters["invalid_observation_timestamps"],
            "underlying_synchronization": "UNSUPPORTED_PHYSICALLY_ABSENT",
            "operator_identity": "UNSUPPORTED_PHYSICALLY_ABSENT",
            "large_move_control": "NOT_EXECUTED_IN_MECHANICS_CANARY",
        },
        "determinism": parity,
        "safety": {
            "economic_interpretation": False,
            "counterfactual_exit_replay": False,
            "exit_simulation": False,
            "threshold_optimization": False,
            "model_fitting": False,
            "feature_selection": False,
            "system_reconstruction": False,
            "phase_b_accesses": 0,
            "holdout_exposed": False,
            "r011_r019_mutated": False,
            "production_logic_changed": False,
            "external_data": False,
        },
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    state_counts_json = {str(key) if key is not None else "UNBOUND": value for key, value in state_path_counts.items()}
    write_json(OUT / "path_binding_manifest.json", {"authority": result["authority"], "dates": dates, "state_counts": state_counts_json, "errors": errors})
    write_json(OUT / "path_completeness_report.json", {"counts": dict(class_counts), "source_values": dict(source_values), "non_monotonic_paths": counters["non_monotonic_paths"], "duplicate_timestamps": counters["duplicate_timestamps"]})
    with (OUT / "event_table.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
    write_json(OUT / "normalized_path_profile_aggregate.json", {"normalized_time_bin_counts": dict(normalized_bins), "path_count": len(rows), "descriptive_only": True})
    write_json(OUT / "state_comparison_aggregate.json", {"state_path_counts": state_counts_json, "comparison_scope": "mechanics_only_no_economic_interpretation"})
    write_json(OUT / "temporal_instability_comparison.json", {"selected_dates": dates, "state_path_counts_by_date": {date: sum(1 for row in rows if row["decision_date"] == date) for date in dates}, "interpretation": "NOT_EXECUTED_IN_CANARY"})
    write_json(OUT / "horizon_operator_diagnostics.json", {"horizons": sorted(HORIZONS), "horizon_path_counts": dict(horizon_counts), "operator_identity": "UNSUPPORTED_PHYSICALLY_ABSENT"})
    write_json(OUT / "r019b_canary_aggregate_v100.json", result)
    result["aggregate_sha256"] = sha_file(OUT / "r019b_canary_aggregate_v100.json")
    write_json(OUT / "r019b_canary_result_v100.json", result)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    terminal.joinpath("compact_result.txt").write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
    terminal.joinpath("errors.txt").write_text("No execution error. R019B mechanics canary completed; no substantive economic interpretation was performed.\n" if not errors else "\n".join(errors) + "\n", encoding="utf-8")
    terminal.joinpath("run_console.txt").write_text("r019b_canary decision=%s dates=%d paths=%d determinism=%s next_gate=%s\n" % (result["decision"], len(dates), len(rows), parity["semantic_hash_parity"], result["next_gate"]), encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
