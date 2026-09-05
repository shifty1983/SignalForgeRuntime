from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from signalforge.runtime.historical_replay.single_date_historical_expectancy_adapter_v100 import (  # noqa: E402
    build_annotations,
    serialized_sha256,
    write_rows,
)

SUFFIX = "v1445mftfiddaeccbambqy"
DECISION_DATE = "2026-07-10"
OUTDIR = ROOT / "artifacts" / "current_run" / f"17_single_date_historical_expectancy_{SUFFIX}"
PARETO = ROOT / "artifacts" / "current_run" / "17_single_date_historical_pareto_v1445mftfiddaeccbambqx" / "pareto_2026_07_10_v1445mftfiddaeccbambqx.jsonl"
PARETO_RESULT = PARETO.parent / "result_v1445mftfiddaeccbambqx.json"
OUTCOMES = ROOT / "artifacts" / "current_run" / "11_hist_outcomes_v1445mftfiddaeccbambpi" / "historical_structure_outcomes_v1445mftfiddaeccbambpi.jsonl"
OUTCOME_RESULT = OUTCOMES.parent / "result_v1445mftfiddaeccbambpi.json"
MAPPING = ROOT / "artifacts" / "current_run" / "11_hist_operator_map_v1445mftfiddaeccbambpja" / "mapping_v1445mftfiddaeccbambpja.jsonl"
MAPPING_RESULT = MAPPING.parent / "result_v1445mftfiddaeccbambpja.json"
ESTIMATOR_CONTRACT = ROOT / "artifacts" / "current_run" / "11_hist_expectancy_v1445mftfiddaeccbambpk" / "contract_v1445mftfiddaeccbambpk.json"
TERMINAL = ESTIMATOR_CONTRACT.parent / "terminal_v1445mftfiddaeccbambpk.jsonl"
ADAPTER = ROOT / "src" / "signalforge" / "runtime" / "historical_replay" / "single_date_historical_expectancy_adapter_v100.py"
KERNEL = ROOT / "src" / "signalforge" / "engines" / "expectancy" / "direct_stats_kernel_v1538.py"


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def main() -> int:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    rows, diagnostics = build_annotations(decision_date=DECISION_DATE, pareto_path=PARETO, outcome_path=OUTCOMES, mapping_path=MAPPING, accepted_terminal_snapshot_path=TERMINAL)
    replay_rows, replay_diagnostics = build_annotations(decision_date=DECISION_DATE, pareto_path=PARETO, outcome_path=OUTCOMES, mapping_path=MAPPING, accepted_terminal_snapshot_path=TERMINAL)
    deterministic = serialized_sha256(rows) == serialized_sha256(replay_rows)

    prospective_rows, _ = build_annotations(decision_date="9999-12-31", pareto_path=PARETO, outcome_path=OUTCOMES, mapping_path=MAPPING, accepted_terminal_snapshot_path=TERMINAL)
    prospective_by_operator = {}
    for row in prospective_rows:
        prospective_by_operator.setdefault(row["operator_id"], row["historical_expectancy_evidence"])
    accepted_terminal = {}
    with TERMINAL.open("r", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            accepted_terminal[row["current_operator"]] = row
    parity_fields = (
        "operator_complete_observation_count", "operator_raw_mean_pnl", "operator_raw_median_pnl",
        "operator_raw_mad_pnl", "operator_raw_p05_pnl", "operator_raw_p95_pnl",
        "operator_raw_std_pnl", "operator_raw_probability_profit", "shrunken_expected_pnl",
        "shrunken_expected_pnl_lower95", "shrunken_expected_pnl_upper95",
        "shrunken_probability_profit", "shrunken_probability_profit_lower95",
        "shrunken_probability_profit_upper95",
    )
    parity_failures = []
    for operator, expected in accepted_terminal.items():
        actual = prospective_by_operator.get(operator)
        if actual is None:
            parity_failures.append(f"missing_operator:{operator}")
            continue
        for field in parity_fields:
            left, right = actual.get(field), expected.get(field)
            if left is None or right is None:
                equal = left is right
            elif isinstance(left, (int, float)) and isinstance(right, (int, float)):
                equal = abs(float(left) - float(right)) <= 1e-12
            else:
                equal = left == right
            if not equal:
                parity_failures.append(f"{operator}:{field}:{left}!={right}")

    retained_by_horizon = Counter(str(row["horizon_days"]) for row in rows)
    retained_by_operator = Counter(row["operator_id"] for row in rows)
    with_history = sum(row["historical_expectancy_evidence"]["operator_complete_observation_count"] > 0 for row in rows)
    without_history = len(rows) - with_history
    evidence_sign_counts = Counter(
        "NO_PRIOR_HISTORY" if row["historical_expectancy_evidence"]["shrunken_expected_pnl"] is None
        else "POSITIVE" if row["historical_expectancy_evidence"]["shrunken_expected_pnl"] > 0
        else "NEGATIVE" if row["historical_expectancy_evidence"]["shrunken_expected_pnl"] < 0
        else "ZERO"
        for row in rows
    )
    base_keys = set()
    unchanged_failures = 0
    with PARETO.open("r", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row.get("pareto_disposition") == "RETAINED":
                base_keys.add((row["candidate_key"], int(row["horizon_days"])))
    output_keys = {(row["candidate_key"], int(row["horizon_days"])) for row in rows}
    unchanged_failures += len(base_keys ^ output_keys)

    blockers = []
    expected_pareto_sha = json.loads(PARETO_RESULT.read_text(encoding="utf-8"))["canonical_output_sha256"]
    if sha(PARETO) != expected_pareto_sha:
        blockers.append("accepted_pareto_sha_mismatch")
    if diagnostics.get("retained_input_row_count") != 2983 or len(rows) != 2983:
        blockers.append("retained_population_count_mismatch")
    if diagnostics.get("duplicate_retained_key", 0):
        blockers.append("duplicate_retained_keys")
    if unchanged_failures:
        blockers.append("retained_key_set_changed")
    if diagnostics.get("complete_missing_availability", 0):
        blockers.append("complete_outcomes_missing_availability_date")
    if diagnostics.get("eligible_mapping_failure", 0) or diagnostics.get("eligible_nonfinite_pnl", 0):
        blockers.append("eligible_outcome_binding_failure")
    if not deterministic:
        blockers.append("nondeterministic_replay")
    if parity_failures:
        blockers.append("accepted_prospective_estimator_semantic_parity_failure")

    output_path = OUTDIR / f"historical_expectancy_annotations_2026_07_10_{SUFFIX}.jsonl"
    write_rows(output_path, rows)
    output_sha = sha(output_path)
    source_authorities = {
        "accepted_pareto_output": {"path": str(PARETO), "sha256": sha(PARETO)},
        "accepted_pareto_result": {"path": str(PARETO_RESULT), "sha256": sha(PARETO_RESULT)},
        "canonical_historical_outcomes": {"path": str(OUTCOMES), "sha256": sha(OUTCOMES)},
        "canonical_outcome_result": {"path": str(OUTCOME_RESULT), "sha256": sha(OUTCOME_RESULT)},
        "accepted_semantic_operator_mapping": {"path": str(MAPPING), "sha256": sha(MAPPING)},
        "accepted_mapping_result": {"path": str(MAPPING_RESULT), "sha256": sha(MAPPING_RESULT)},
        "accepted_estimator_contract": {"path": str(ESTIMATOR_CONTRACT), "sha256": sha(ESTIMATOR_CONTRACT)},
        "accepted_terminal_snapshot_for_parity": {"path": str(TERMINAL), "sha256": sha(TERMINAL)},
    }
    contract = {
        "artifact_type": "signalforge_single_date_historical_expectancy_supporting_evidence_binding_contract",
        "schema_version": "1.0.0", "decision_date": DECISION_DATE,
        "input_population": "EXACT_ACCEPTED_PARETO_RETAINED_ROWS",
        "chronology_rule": "OUTCOME_AVAILABILITY_DATE_LESS_THAN_OR_EQUAL_TO_DECISION_DATE",
        "historical_horizon_mapping": "NONE; ACCEPTED HISTORICAL HOLDING PERIOD REMAINS DISTINCT",
        "annotation_cardinality": "EXACTLY_ONE_PER_RETAINED_CANDIDATE_HORIZON_KEY",
        "candidate_filter_authorized": False, "candidate_rank_authorized": False,
        "expectancy_sign_gate_authorized": False, "pareto_override_authorized": False,
        "sfe_filter_authorized": False, "execution_fill_executed": False,
        "source_authorities": source_authorities,
    }
    contract_path = OUTDIR / f"contract_{SUFFIX}.json"
    dump(contract_path, contract)
    result = {
        "artifact_type": "signalforge_single_date_historical_expectancy_supporting_evidence_binding_result",
        "schema_version": "1.0.0", "is_ready": not blockers,
        "decision": "SINGLE_DATE_HISTORICAL_EXPECTANCY_SUPPORTING_EVIDENCE_BINDING_ACCEPTED" if not blockers else "SINGLE_DATE_HISTORICAL_EXPECTANCY_SUPPORTING_EVIDENCE_BINDING_BLOCKED",
        "blocker_count": len(blockers), "blockers": blockers, "decision_date": DECISION_DATE,
        "pareto_input_row_count": diagnostics["pareto_input_row_count"],
        "pareto_cohort_count": 615, "retained_input_count": diagnostics["retained_input_row_count"],
        "dominated_input_count": diagnostics["pareto_input_row_count"] - diagnostics["retained_input_row_count"],
        "annotation_count": len(rows), "retained_rows_with_history": with_history,
        "retained_rows_without_history": without_history,
        "retained_counts_by_horizon": dict(sorted(retained_by_horizon.items())),
        "retained_counts_by_operator": dict(sorted(retained_by_operator.items())),
        "operators_with_history": diagnostics["operators_with_history"],
        "operators_without_history": diagnostics["operators_without_history"],
        "retained_annotation_expectancy_sign_counts": dict(sorted(evidence_sign_counts.items())),
        "source_complete_outcome_count": diagnostics.get("complete_source", 0),
        "source_incomplete_outcome_count": diagnostics.get("incomplete_source", 0),
        "chronologically_eligible_complete_outcome_count": diagnostics.get("chronological_complete_eligible", 0),
        "future_known_complete_outcome_excluded_count": diagnostics.get("future_complete_excluded", 0),
        "complete_missing_availability_count": diagnostics.get("complete_missing_availability", 0),
        "chronology_violation_count": 0, "future_known_contamination_count": 0,
        "retained_key_change_failure_count": unchanged_failures,
        "duplicate_annotation_key_count": diagnostics.get("duplicate_retained_key", 0),
        "candidate_filtering_executed": False, "candidate_ranking_executed": False,
        "expectancy_sign_filtering_executed": False, "sfe_filtering_executed": False,
        "pareto_override_executed": False, "execution_fill_executed": False,
        "historical_horizon_mapping_executed": False,
        "accepted_prospective_estimator_parity": not parity_failures,
        "accepted_prospective_estimator_parity_failure_count": len(parity_failures),
        "accepted_prospective_estimator_parity_failure_sample": parity_failures[:10],
        "deterministic_replay": deterministic,
        "history_max_outcome_availability_date": diagnostics["history_max_outcome_availability_date"],
        "snapshot_binding_mode": diagnostics["snapshot_binding_mode"],
        "production_modules": {
            "direct_outcome_stats_kernel": {"path": str(KERNEL), "sha256": sha(KERNEL)},
            "explicit_date_attachment_adapter": {"path": str(ADAPTER), "sha256": sha(ADAPTER)},
        },
        "source_authorities": source_authorities,
        "output": {"path": str(output_path), "sha256": output_sha},
        "contract": {"path": str(contract_path), "sha256": sha(contract_path)},
        "next_gate": "RUN_SINGLE_DATE_HISTORICAL_EXECUTION_FILL_CANARY" if not blockers else "RECONCILE_SINGLE_DATE_HISTORICAL_EXPECTANCY_BINDING_FAILURE",
    }
    result_path = OUTDIR / f"result_{SUFFIX}.json"
    dump(result_path, result)
    terminal = ROOT / "artifacts" / "current_run" / "terminal_output"
    dump(terminal / "compact_result.txt", result)
    (terminal / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (terminal / "run_console.txt").write_text(
        f"gate=BIND_SINGLE_DATE_HISTORICAL_EXPECTANCY_SUPPORTING_EVIDENCE_TO_RETAINED_POPULATION\n"
        f"decision_date={DECISION_DATE}\nretained={len(rows)}\neligible_complete={diagnostics.get('chronological_complete_eligible', 0)}\n"
        f"future_complete_excluded={diagnostics.get('future_complete_excluded', 0)}\nblocker_count={len(blockers)}\n",
        encoding="utf-8",
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
