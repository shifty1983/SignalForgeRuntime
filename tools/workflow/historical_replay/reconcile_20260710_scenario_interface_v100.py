from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from signalforge.engines.valuation import forecast_conditioned_scenarios_v100 as core
from signalforge.engines.valuation import production_forecast_conditioned_scenarios_v100 as current
from signalforge.runtime.historical_replay import explicit_date_forecast_scenario_adapter_v100 as historical


GATE = "RECONCILE_2026_07_10_PRODUCTION_FORECAST_SCENARIO_INTERFACE_BINDING"
NEXT_GATE = "RUN_SINGLE_DATE_HISTORICAL_FORECAST_CONDITIONED_VALUATION_CANARY"
CURRENT_FORECAST = ROOT / "artifacts/current_run/02_forecast/02C_frozen_v148/signalforge_calibrated_forecast_replay_v148.jsonl"
HISTORICAL_FORECAST = ROOT / "artifacts/current_run/17_explicit_historical_forecast_v1445mftfiddaeccbambqr/forecast_2026_07_10_v1445mftfiddaeccbambqr.jsonl"
CORE_PATH = ROOT / "src/signalforge/engines/valuation/forecast_conditioned_scenarios_v100.py"
CURRENT_ADAPTER_PATH = ROOT / "src/signalforge/engines/valuation/production_forecast_conditioned_scenarios_v100.py"
HISTORICAL_ADAPTER_PATH = ROOT / "src/signalforge/runtime/historical_replay/explicit_date_forecast_scenario_adapter_v100.py"
IV_BOUNDARY_PATH = ROOT / "src/signalforge/engines/valuation/production_nonnegative_scenario_iv_boundary_resolver_v100.py"
STRUCTURE_PATH = ROOT / "src/signalforge/engines/valuation/production_forecast_conditioned_structure_valuation_v100.py"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def load_rows(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig") as f:
        return [json.loads(line) for line in f if line.strip()]


def dist_dict(value):
    return value.to_dict()


def semantic_digest(values: list[dict]) -> str:
    return hashlib.sha256(("\n".join(canonical(x) for x in values) + "\n").encode("utf-8")).hexdigest()


def run(args) -> int:
    blockers: list[str] = []
    current_rows = load_rows(CURRENT_FORECAST)
    historical_rows = load_rows(HISTORICAL_FORECAST)

    current_outputs: list[dict] = []
    parity_outputs: list[dict] = []
    input_parity_failures = 0
    distribution_parity_failures = 0
    deterministic_failures = 0
    for row in current_rows:
        current_request = current.ProductionForecastScenarioRequest("2026-08-27", row)
        history_request = historical.ExplicitDateHistoricalScenarioRequest("2026-08-27", row)
        a_input = current.build_scenario_input(current_request)
        b_input = historical.build_scenario_input(history_request)
        if asdict(a_input) != asdict(b_input):
            input_parity_failures += 1
        a = dist_dict(current.build_distribution(current_request))
        b = dist_dict(historical.build_distribution(history_request))
        replay = dist_dict(historical.build_distribution(history_request))
        if a != b:
            distribution_parity_failures += 1
        if b != replay:
            deterministic_failures += 1
        current_outputs.append(a)
        parity_outputs.append(b)

    historical_outputs: list[dict] = []
    historical_deterministic_failures = 0
    probability_failures = 0
    scenario_id_failures = 0
    for row in historical_rows:
        request = historical.ExplicitDateHistoricalScenarioRequest("2026-07-10", row)
        value = dist_dict(historical.build_distribution(request))
        replay = dist_dict(historical.build_distribution(request))
        if value != replay:
            historical_deterministic_failures += 1
        ids = [node["scenario_id"] for node in value["nodes"]]
        if len(ids) != 6 or len(ids) != len(set(ids)):
            scenario_id_failures += 1
        if abs(sum(float(node["probability"]) for node in value["nodes"]) - 1.0) > 1e-10:
            probability_failures += 1
        historical_outputs.append(value)

    current_keys = {(x["symbol"], int(x["horizon_days"])) for x in current_outputs}
    history_keys = {(x["symbol"], int(x["horizon_days"])) for x in historical_outputs}
    expected_horizons = [5, 10, 20, 40, 60]
    historical_source_text = HISTORICAL_ADAPTER_PATH.read_text(encoding="utf-8-sig").lower()
    import_lines = [
        line.strip() for line in historical_source_text.splitlines()
        if line.strip().startswith(("import ", "from "))
    ]
    contamination_count = sum(
        any(token in line for token in ("alpaca", "backtest"))
        for line in import_lines
    ) + int("bound_forecast_source" in historical_source_text)

    facts = {
        "current_row_count": len(current_rows),
        "current_symbol_count": len({x["symbol"] for x in current_outputs}),
        "current_horizons": sorted({int(x["horizon_days"]) for x in current_outputs}),
        "current_duplicate_key_count": len(current_outputs) - len(current_keys),
        "input_parity_failure_count": input_parity_failures,
        "distribution_parity_failure_count": distribution_parity_failures,
        "current_deterministic_failure_count": deterministic_failures,
        "current_output_sha256": semantic_digest(current_outputs),
        "historical_parity_output_sha256": semantic_digest(parity_outputs),
        "historical_row_count": len(historical_rows),
        "historical_symbol_count": len({x["symbol"] for x in historical_outputs}),
        "historical_horizons": sorted({int(x["horizon_days"]) for x in historical_outputs}),
        "historical_duplicate_key_count": len(historical_outputs) - len(history_keys),
        "historical_scenario_node_count": sum(len(x["nodes"]) for x in historical_outputs),
        "historical_probability_failure_count": probability_failures,
        "historical_scenario_id_failure_count": scenario_id_failures,
        "historical_deterministic_failure_count": historical_deterministic_failures,
        "historical_output_sha256": semantic_digest(historical_outputs),
        "current_or_future_data_contamination_count": contamination_count,
    }
    required = (
        len(current_rows) == 965,
        facts["current_symbol_count"] == 193,
        facts["current_horizons"] == expected_horizons,
        facts["current_duplicate_key_count"] == 0,
        input_parity_failures == 0,
        distribution_parity_failures == 0,
        deterministic_failures == 0,
        facts["current_output_sha256"] == facts["historical_parity_output_sha256"],
        len(historical_rows) == 965,
        facts["historical_symbol_count"] == 193,
        facts["historical_horizons"] == expected_horizons,
        facts["historical_duplicate_key_count"] == 0,
        facts["historical_scenario_node_count"] == 5790,
        probability_failures == 0,
        scenario_id_failures == 0,
        historical_deterministic_failures == 0,
        contamination_count == 0,
        core.ENGINE_ID == "signalforge_forecast_conditioned_scenario_model_v100",
        current.BOUND_FORECAST_DECISION_DATE == "2026-08-27",
    )
    if not all(required):
        blockers.append("explicit_date_scenario_interface_invariant_failure")

    result = {
        "artifact_type": "signalforge_explicit_date_historical_scenario_interface_reconciliation",
        "schema_version": "1.0.0",
        "gate": GATE,
        "is_ready": not blockers,
        "decision": "EXPLICIT_DATE_HISTORICAL_SCENARIO_INTERFACE_ACCEPTED" if not blockers else "EXPLICIT_DATE_HISTORICAL_SCENARIO_INTERFACE_BLOCKED",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "ownership": {
            "production_scenario_core": {"path": str(CORE_PATH), "sha256": sha(CORE_PATH), "callables": ["build_distribution", "build_path", "path_point"]},
            "current_date_adapter": {"path": str(CURRENT_ADAPTER_PATH), "sha256": sha(CURRENT_ADAPTER_PATH), "request": "ProductionForecastScenarioRequest", "callables": ["build_scenario_input", "build_distribution", "build_path"]},
            "historical_explicit_date_adapter": {"path": str(HISTORICAL_ADAPTER_PATH), "sha256": sha(HISTORICAL_ADAPTER_PATH), "request": "ExplicitDateHistoricalScenarioRequest", "callables": ["build_scenario_input", "build_distribution", "build_path"]},
            "old_restriction": {"path": str(CURRENT_ADAPTER_PATH), "line": 62, "reason": "ProductionForecastScenarioRequest.validate requires decision_date == BOUND_FORECAST_DECISION_DATE (2026-08-27)"},
            "core_mathematics_date_agnostic": True,
            "prospective_adapter_unchanged": sha(CURRENT_ADAPTER_PATH) == "2df0011709bef9f506064b0629c87a3082e0540e08feaabf15e03304f9e5859c",
        },
        "inputs": {
            "current_forecast": {"path": str(CURRENT_FORECAST), "sha256": sha(CURRENT_FORECAST)},
            "historical_forecast": {"path": str(HISTORICAL_FORECAST), "sha256": sha(HISTORICAL_FORECAST)},
        },
        "parity_2026_08_27": {"status": "EXACT_FIELD_LEVEL_AND_CANONICAL_HASH_PARITY" if distribution_parity_failures == 0 else "FAILED", **{k: v for k, v in facts.items() if k.startswith("current_") or k in {"input_parity_failure_count", "distribution_parity_failure_count", "historical_parity_output_sha256"}}},
        "binding_2026_07_10": {"status": "READY" if not blockers else "BLOCKED", **{k: v for k, v in facts.items() if k.startswith("historical_") or k == "current_or_future_data_contamination_count"}},
        "preserved_downstream_authorities": {
            "nonnegative_scenario_iv_boundary": {"path": str(IV_BOUNDARY_PATH), "sha256": sha(IV_BOUNDARY_PATH), "executed": False, "status": "UNCHANGED_DEFERRED_TO_VALUATION"},
            "disposition_and_settlement_semantics": {"path": str(STRUCTURE_PATH), "sha256": sha(STRUCTURE_PATH), "executed": False, "status": "UNCHANGED_NOT_APPLICABLE_TO_SCENARIO_GENERATION"},
        },
        "scope": {"scenario_generation_executed": True, "structure_valuation_executed": False, "valuation_accepted": False, "pareto_executed": False, "execution_fill_executed": False, "portfolio_allocation_executed": False, "order_generation_executed": False},
        "deterministic_replay": deterministic_failures == 0 and historical_deterministic_failures == 0,
        "next_gate": NEXT_GATE if not blockers else GATE,
    }
    args.result.parent.mkdir(parents=True, exist_ok=True)
    args.result.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    args.contract.write_text(json.dumps({
        "artifact_type": "signalforge_explicit_date_historical_scenario_interface_contract",
        "status": "COMPLETE_ACCEPTED" if not blockers else "BLOCKED",
        "decision": result["decision"],
        "result": str(args.result),
        "result_sha256": sha(args.result),
        "production_core_sha256": sha(CORE_PATH),
        "current_adapter_sha256": sha(CURRENT_ADAPTER_PATH),
        "historical_adapter_sha256": sha(HISTORICAL_ADAPTER_PATH),
        "valuation_executed": False,
        "next_gate": result["next_gate"],
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0 if not blockers else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    return run(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
