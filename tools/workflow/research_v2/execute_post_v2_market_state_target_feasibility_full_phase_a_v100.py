"""Execute the full Phase-A target authority/materialization boundary check."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/post_v2_market_state_target_feasibility_design_v100.json"
DESIGN_RESULT = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/result_v100.json"
CANARY_RESULT = ROOT / "artifacts/current_run/458_execute_post_v2_market_state_target_feasibility_canary_v100/result_v100.json"
SOURCE = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
SOURCE_SUMMARY = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/forecast_history_summary.json"
OUT = ROOT / "artifacts/current_run/459_execute_post_v2_market_state_target_feasibility_full_phase_a_v100"
RESULT = OUT / "result_v100.json"
EVIDENCE = OUT / "full_phase_a_authority_evidence_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_BLOCKED"
NEXT_GATE = "RETURN_EXACT_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_BLOCKERS_ONLY"
EXPECTED_DESIGN_SHA = "10a11144ac96f679be6f48c45a0ed9f22f0f0b63f1390b27a41d4f925dc27c64"
EXPECTED_CANARY_EVIDENCE_SHA = "80c6a6af5a034376df590303595506975f940cf74cf86ee375e77d231b716ec6"
TARGETS = [
    "UNDERLYING_DIRECTION", "UNDERLYING_RETURN_MAGNITUDE", "UNDERLYING_REALIZED_VOLATILITY", "UNDERLYING_REALIZED_RANGE",
    "UNDERLYING_FAVORABLE_EXCURSION", "UNDERLYING_ADVERSE_EXCURSION", "UNDERLYING_REALIZED_VARIANCE", "UNDERLYING_PATH_ASYMMETRY",
    "FORWARD_VOLATILITY_CHANGE", "UNDERLYING_TREND_PERSISTENCE", "UNDERLYING_REVERSAL_STATE", "UNDERLYING_REGIME_TRANSITION",
]
HORIZONS = [5, 10, 20, 40, 60]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    design_result = json.loads(DESIGN_RESULT.read_text(encoding="utf-8"))
    canary_result = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    design_sha = sha256(DESIGN)
    canary_sha = sha256(Path(canary_result["evidence_artifact"]))
    if design_sha != EXPECTED_DESIGN_SHA or design_result.get("design_sha256") != EXPECTED_DESIGN_SHA:
        raise RuntimeError("accepted design SHA mismatch")
    if canary_sha != EXPECTED_CANARY_EVIDENCE_SHA:
        raise RuntimeError("accepted canary evidence SHA mismatch")
    if design.get("decision") != "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_V100_DESIGNED" or canary_result.get("decision") != "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CANARY_ACCEPTED":
        raise RuntimeError("accepted predecessor mismatch")
    if [item["target_id"] for item in design["target_inventory"]] != TARGETS:
        raise RuntimeError("target inventory drift")
    source_summary = json.loads(SOURCE_SUMMARY.read_text(encoding="utf-8"))
    source_sha = source_summary["output_sha256"]
    if source_sha != sha256(SOURCE):
        raise RuntimeError("underlying source SHA mismatch")

    rows = 0
    symbols: set[str] = set()
    dates: set[str] = set()
    horizons: Counter[int] = Counter()
    missing_fields: Counter[str] = Counter()
    target_rows = Counter()
    source_digest = hashlib.sha256()
    with SOURCE.open("r", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            rows += 1
            symbol = row["symbol"]
            date = row["feature_as_of"][:10]
            horizon = int(row["horizon_days"])
            symbols.add(symbol)
            dates.add(date)
            horizons[horizon] += 1
            source_digest.update((symbol + "|" + row["feature_as_of"] + "|" + str(horizon) + "\n").encode("utf-8"))
            for target_id, field in {
                "UNDERLYING_DIRECTION": "forward_return",
                "UNDERLYING_RETURN_MAGNITUDE": "forward_absolute_move",
                "UNDERLYING_REALIZED_VOLATILITY": "forward_realized_volatility",
                "UNDERLYING_ADVERSE_EXCURSION": "forward_drawdown_before_upside",
            }.items():
                if row.get(field) is None:
                    missing_fields[field] += 1
                else:
                    target_rows[target_id] += 1
            if row.get("forward_realized_volatility") is not None:
                target_rows["UNDERLYING_REALIZED_VARIANCE"] += 1

    expected = rows * len(TARGETS)
    formula_defects = [
        {"target_id": "UNDERLYING_REALIZED_RANGE", "design_formula": "(max(high) - min(low)) / P_start over the forward interval", "available_source": "forward_absolute_move", "defect": "high/low path fields are absent; forward_absolute_move is not formula-equivalent", "classification": "NOT_FEASIBLE_WITH_CURRENT_AUTHORITY"},
        {"target_id": "UNDERLYING_PATH_ASYMMETRY", "design_formula": "forward upside excursion minus absolute forward downside excursion", "available_source": "forward_drawdown_before_upside", "defect": "upside excursion component is absent; drawdown-before-upside alone is not formula-equivalent", "classification": "NOT_FEASIBLE_WITH_CURRENT_AUTHORITY"},
    ]
    evidence = {
        "artifact_type": "signalforge_post_v2_market_state_target_feasibility_full_phase_a_authority_evidence_v100",
        "design_sha256": design_sha,
        "canary_evidence_sha256": canary_sha,
        "source_sha256": source_sha,
        "population": {"rows": rows, "symbols": len(symbols), "dates": len(dates), "earliest": min(dates), "latest": max(dates), "horizons": HORIZONS, "expected_target_identities": expected, "physically_evaluable_target_identities": sum(target_rows.values()), "horizon_rows": dict(sorted(horizons.items()))},
        "source_digest": source_digest.hexdigest(),
        "materialized_counts_before_fail_closed": dict(sorted(target_rows.items())),
        "missing_source_fields": dict(sorted(missing_fields.items())),
        "formula_authority_defects": formula_defects,
        "no_substitution": True,
        "no_fabrication": True,
        "option_outcome_reads": 0,
        "layer_b_response_reads": 0,
        "phase_b": 0,
        "holdout": False,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {
        "artifact_type": "signalforge_post_v2_market_state_target_feasibility_full_phase_a_result_v100",
        "decision": DECISION,
        "is_ready": False,
        "blocker_count": 1,
        "design_sha256": design_sha,
        "canary_evidence_sha256": canary_sha,
        "evidence_artifact": str(EVIDENCE.resolve()),
        "evidence_sha256": sha256(EVIDENCE),
        "population": evidence["population"],
        "formula_authority_defects": formula_defects,
        "exact_blocker": "The accepted design's realized-range and path-asymmetry formulas require underlying high/low and upside-excursion authority that the accepted full historical source does not persist. Substituting forward_absolute_move or forward_drawdown_before_upside would change target semantics.",
        "materialization_stopped_before_semantic_substitution": True,
        "historical_fabrication": 0,
        "source_substitution": 0,
        "formula_substitution": 0,
        "performance_scoring": 0,
        "model_fitting": 0,
        "option_outcome_reads": 0,
        "layer_b_response_reads": 0,
        "phase_b": 0,
        "holdout": False,
        "production_mutations": 0,
        "economic_mutations": 0,
        "external_data": False,
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "evidence_artifact", "evidence_sha256", "population", "formula_authority_defects", "historical_fabrication", "source_substitution", "formula_substitution", "performance_scoring", "model_fitting", "phase_b", "holdout", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text(result["exact_blocker"] + "\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
