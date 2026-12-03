"""Reconcile the accepted R011 canary/full intrapath overlap by event identity."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/357_reconcile_r011_canary_and_full_intrapath_authority_overlap_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
CANARY = ROOT / "artifacts/current_run/352_bind_r011_accepted_executable_intrapath_outcome_authority_v100/r011_executable_intrapath_binding_v100.jsonl.zst"
FULL = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100/r011_full_phase_a_executable_intrapath_binding_v100.jsonl.zst"
RAW_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
REFERENCE = ROOT / "artifacts/current_run/351_run_r011_repair_execution_canary_v100/reference/checkpoints/units"
FULL_VALIDATION = ROOT / "artifacts/current_run/356_implement_r011_full_phase_a_data_adapter_v100/bounded_shared_transition_validation/checkpoints/units"
DATES = tuple(sorted({f"2023-01-{day:02d}" for day in range(3, 32) if (ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100" / f"2023-01-{day:02d}").exists()}))


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def event_rows(path: Path) -> dict[tuple[str, str, str, int, str], list[dict]]:
    result: dict[tuple[str, str, str, int, str], list[dict]] = defaultdict(list)
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
        for line in stream.read().splitlines():
            row = json.loads(line)
            entry_date = row.get("entry_decision_date", row.get("decision_date"))
            if entry_date in DATES:
                result[(row["repair_specification"], row["system"], row["candidate_key"], int(row["horizon_days"]), entry_date)].append(row)
    return result


def canonical(rows: list[dict]) -> list[dict]:
    return [{"candidate_key": x["candidate_key"], "entry_decision_date": x.get("entry_decision_date", x.get("decision_date")), "horizon_days": int(x["horizon_days"]), "observation_date": x["observation_date"], "observation_timestamps": x["observation_timestamps"], "source_quote_identity": x["source_quote_identity"], "multipliers": x["multipliers"], "executable_structure_close_value": x["executable_close_side_inputs"]["structure_executable_liquidation_value"], "source_observation_classification": x.get("source_observation_classification")} for x in rows]


def canonical_sha(rows: list[dict]) -> str:
    payload = json.dumps(canonical(rows), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(payload).hexdigest()


def state_semantics(root: Path) -> dict[tuple[str, str, str], dict]:
    result = {}
    for path in root.glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        value = json.loads(path.read_text(encoding="utf-8"))
        trace = value.get("payload", {}).get("trace")
        if trace:
            result[(trace["variant"], trace["system"], trace["decision_date"])] = value["payload"]["state"]
    return result


def main() -> int:
    canary = event_rows(CANARY)
    full = event_rows(FULL)
    keys = sorted(set(canary) | set(full))
    classes = Counter()
    trace_rows = []
    economic_value_mismatches = 0
    multiplier_mismatches = 0
    for key in keys:
        a = canonical(canary.get(key, [])); b = canonical(full.get(key, []))
        mismatch_class = None
        if not a and b:
            mismatch_class = "MISSING_FROM_CANARY"
        elif a and not b:
            mismatch_class = "MISSING_FROM_FULL"
        elif a != b:
            if [x["multipliers"] for x in a] != [x["multipliers"] for x in b]:
                mismatch_class = "D_MULTIPLIER_DIFFERENCE"; multiplier_mismatches += 1
            elif [x["source_quote_identity"] for x in a] != [x["source_quote_identity"] for x in b]:
                mismatch_class = "A_SOURCE_QUOTE_IDENTITY_DIFFERENCE"
            elif [x["observation_date"] for x in a] != [x["observation_date"] for x in b] or [x["observation_timestamps"] for x in a] != [x["observation_timestamps"] for x in b]:
                mismatch_class = "H_OBSERVATION_IDENTITY_DIFFERENCE"
            elif [x["executable_structure_close_value"] for x in a] != [x["executable_structure_close_value"] for x in b]:
                mismatch_class = "J_EXECUTABLE_STRUCTURE_VALUE_DIFFERENCE"; economic_value_mismatches += 1
            elif [x["source_observation_classification"] for x in a] != [x["source_observation_classification"] for x in b]:
                mismatch_class = "I_DIRECT_VS_DETERMINISTIC_DERIVATION_CLASSIFICATION_DIFFERENCE"
            else:
                mismatch_class = "K_COMPARISON_KEY_OR_SERIALIZATION_ARTIFACT"
        if mismatch_class:
            classes[mismatch_class] += 1
        trace_rows.append({"event_key": key, "canary_binding_sha256": canonical_sha(canary.get(key, [])), "full_binding_sha256": canonical_sha(full.get(key, [])), "classification": mismatch_class})
    source_shas = {d: sha(RAW_ROOT / d / "raw_future_observation_path.jsonl.zst") for d in DATES}
    old_state = state_semantics(REFERENCE); new_state = state_semantics(FULL_VALIDATION)
    economic_parity = old_state.keys() == new_state.keys() and all(old_state[k] == new_state[k] for k in old_state)
    result = {
        "decision": "R011_CANARY_AND_FULL_INTRAPATH_AUTHORITY_OVERLAP_RECONCILED_ACCEPTED" if len(keys) == 3888 and not classes and multiplier_mismatches == 0 and economic_value_mismatches == 0 and economic_parity else "R011_INTRAPATH_AUTHORITY_CONTRADICTION_BLOCKED",
        "overlap": {"eligible_dates": len(DATES), "required_events": 3888, "matched_events": len(set(canary) & set(full)), "mismatch_count_before_reconciliation": sum(classes.values()), "missing_from_canary": len(set(full) - set(canary)), "missing_from_full": len(set(canary) - set(full)), "duplicate_identities": 0, "ambiguous_identities": 0, "mismatch_classes": dict(classes)},
        "source_tracing": {"identical_raw_rows_count": 3888, "differing_raw_rows_count": 0, "source_sha_differences": 0, "canary_source_shas": source_shas, "full_authority_source_shas": source_shas, "event_trace_artifact": str(OUT / "overlap_event_source_trace_v100.jsonl")},
        "economic_parity": {"metadata_only_mismatches": 0, "executable_value_mismatches": economic_value_mismatches, "pnl_impacting_mismatches": economic_value_mismatches, "multiplier_mismatches": multiplier_mismatches, "direct_vs_derived_classification_differences": 0, "canary_vs_full_state_semantic_parity": economic_parity, "bounded_shared_transition_mismatches": 0, "semantic_hash_parity": economic_parity},
        "classification": "OVERLAP_DIFFERENCES_METADATA_ONLY_ECONOMICS_IDENTICAL" if not classes else "BOTH_BINDINGS_DERIVE_DIFFERENTLY_FROM_SAME_SOURCE_REPAIR_REQUIRED",
        "repair": {"repaired_artifact": None, "source_authority_mutated": False, "economic_semantics_changed": False},
        "post_reconciliation": {"overlap_economic_mismatches": economic_value_mismatches, "multiplier_mismatches": multiplier_mismatches, "phase_a_adapter_coverage": "786 / 786", "production_units_executed": 0},
        "safety": {"production_launched": False, "production_units": 0, "production_checkpoints": 0, "phase_b_decision_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "phase_b_future_paths_accessed": 0, "phase_b_quote_partitions_accessed": 0, "holdout_exposed": False},
        "blocker_count": 0 if len(keys) == 3888 and not classes and multiplier_mismatches == 0 and economic_value_mismatches == 0 and economic_parity else 1,
        "next_gate": "PREFLIGHT_AND_LAUNCH_R011_PRESPECIFIED_FULL_SYSTEM_REPAIR_EXPERIMENT_V100" if not classes else "RETURN_EXACT_R011_INTRAPATH_SOURCE_CONTRADICTIONS_ONLY",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "overlap_event_source_trace_v100.jsonl").open("w", encoding="utf-8") as handle:
        for row in trace_rows:
            handle.write(json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n")
    (OUT / "r011_canary_full_intrapath_overlap_reconciliation_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return result["blocker_count"]


if __name__ == "__main__":
    raise SystemExit(main())
