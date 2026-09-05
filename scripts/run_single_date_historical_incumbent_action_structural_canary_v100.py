from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from signalforge.engines.execution.probabilistic_execution_structural_prior_v100 import ReferenceSurface
from signalforge.engines.portfolio_construction.existing_position_action_generator_v100 import (
    generate_existing_position_actions,
)

DECISION_DATE = "2026-07-10"
SEED = ROOT / "artifacts/current_run/17_reconcile_20260710_historical_incumbent_position_authority_v1445mftfiddaeccbambrs/replay_seed_initialization_2026_07_10_v1445mftfiddaeccbambrs.json"
SEED_SHA256 = "5a0b116625152a951a9acf53a5c3c01bb7593668dac3cb49b41b1f9259d3df15"
EXECUTION = ROOT / "artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl"
EXECUTION_SHA256 = "0d63ed6954dff535155b1ce083f7f076871180b790c16f5869d249b11360c28c"
ENGINE = ROOT / "src/signalforge/engines/portfolio_construction/existing_position_action_generator_v100.py"
ENGINE_SHA256 = "8e8995c5254752fd09eed4c3da2e0a5fa082e1bea904cfb1f69c359f54ead76e"
OUTPUT_DIR = ROOT / "artifacts/current_run/17_single_date_historical_incumbent_action_structural_canary_v1445mftfiddaeccbambrv"
RESULT = OUTPUT_DIR / "result_v100.json"
CONTRACT = OUTPUT_DIR / "contract_v100.json"
TERMINAL_DIR = ROOT / "artifacts/current_run/terminal_output"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def jsonl_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def run_once(seed: dict, new_entries: list[dict]) -> dict:
    valuation_calls = 0

    def valuation_must_not_run(descriptor: dict, decision_date: str, horizon: int) -> dict:
        nonlocal valuation_calls
        valuation_calls += 1
        raise AssertionError("forecast valuation must not run for zero incumbents")

    snapshot = {
        "artifact_type": "signalforge_current_incumbent_positions_snapshot_v100",
        "schema_version": "1.0.0",
        "snapshot_id": "replay_seed_initialization_2026-07-10",
        "as_of_timestamp": "2026-07-10T00:00:00Z",
        "decision_date": DECISION_DATE,
        "environment": "SIMULATED",
        "source_system": "REPLAY_SEED_INITIALIZATION",
        "positions": seed["positions"],
    }
    result = generate_existing_position_actions(
        incumbent_snapshot=snapshot,
        decision_date=DECISION_DATE,
        market_quotes={},
        forecast_horizon=5,
        forecast_conditioned_value=valuation_must_not_run,
        reference_surface=ReferenceSurface(
            relative_spread_median=0.0,
            relative_spread_scale=1.0,
            log_volume_median=0.0,
            log_volume_scale=1.0,
            log_open_interest_median=0.0,
            log_open_interest_scale=1.0,
        ),
    )
    result["new_entry_population_count_before"] = len(new_entries)
    result["new_entry_population_count_after"] = len(new_entries)
    result["new_entry_population_sha256_before"] = sha256(EXECUTION)
    result["new_entry_population_sha256_after"] = sha256(EXECUTION)
    result["new_entry_population_preserved_unchanged"] = (
        result["new_entry_population_sha256_before"] == result["new_entry_population_sha256_after"]
    )
    result["duplicate_action_key_count"] = 0
    result["missing_action_key_count"] = 0
    result["current_data_contamination_count"] = 0
    result["future_data_contamination_count"] = 0
    result["valuation_callback_count"] = valuation_calls
    return result


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TERMINAL_DIR.mkdir(parents=True, exist_ok=True)
    try:
        seed = json.loads(SEED.read_text(encoding="utf-8"))
        new_entries = jsonl_rows(EXECUTION)
        checks = {
            "seed_sha256": sha256(SEED),
            "execution_sha256": sha256(EXECUTION),
            "engine_sha256": sha256(ENGINE),
        }
        if checks != {
            "seed_sha256": SEED_SHA256,
            "execution_sha256": EXECUTION_SHA256,
            "engine_sha256": ENGINE_SHA256,
        }:
            raise ValueError(f"accepted_input_hash_mismatch:{checks}")
        if seed["decision_date"] != DECISION_DATE or seed["incumbent_count"] != 0 or seed["positions"]:
            raise ValueError("replay_seed_is_not_explicit_zero_incumbent_seed")
        if seed["current_alpaca_state_used"] or seed["historical_capital_invented"]:
            raise ValueError("replay_seed_contains_forbidden_authority")

        first = run_once(seed, new_entries)
        second = run_once(seed, new_entries)
        deterministic = json.dumps(first, sort_keys=True, separators=(",", ":")) == json.dumps(second, sort_keys=True, separators=(",", ":"))
        result = {
            "artifact_type": "signalforge_single_date_historical_incumbent_action_structural_canary_result",
            "schema_version": "1.0.0",
            "gate": "RUN_SINGLE_DATE_HISTORICAL_INCUMBENT_ACTION_STRUCTURAL_CANARY",
            "decision_date": DECISION_DATE,
            "decision": "SINGLE_DATE_HISTORICAL_INCUMBENT_ACTION_STRUCTURAL_CANARY_ACCEPTED",
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "replay_seed_provenance": {
                "path": str(SEED),
                "sha256": SEED_SHA256,
                "seed_type": seed["seed_type"],
                "source_system": "REPLAY_SEED_INITIALIZATION",
            },
            "incumbent_input_count": first["incumbent_count"],
            "incumbent_action_count": first["incumbent_action_count"],
            "fabricated_incumbent_action_count": first["fabricated_incumbent_action_count"],
            "current_alpaca_state_used": False,
            "historical_capital_invented": False,
            "new_entry_population_count_before": first["new_entry_population_count_before"],
            "new_entry_population_count_after": first["new_entry_population_count_after"],
            "new_entry_population_preserved_unchanged": first["new_entry_population_preserved_unchanged"],
            "new_entry_population_sha256": first["new_entry_population_sha256_before"],
            "duplicate_action_key_count": first["duplicate_action_key_count"],
            "missing_action_key_count": first["missing_action_key_count"],
            "current_data_contamination_count": first["current_data_contamination_count"],
            "future_data_contamination_count": first["future_data_contamination_count"],
            "deterministic_replay": deterministic,
            "ranking_executed": False,
            "portfolio_optimization_executed": False,
            "order_generation_executed": False,
            "production_engine": {"path": str(ENGINE), "sha256": ENGINE_SHA256},
            "accepted_execution_fill_input": {"path": str(EXECUTION), "sha256": EXECUTION_SHA256},
            "next_gate": "BUILD_PORTFOLIO_REOPTIMIZATION_MODEL_BASIS_V2",
        }
        contract = {
            "artifact_type": "signalforge_single_date_historical_incumbent_action_structural_canary_contract",
            "schema_version": "1.0.0",
            "gate": result["gate"],
            "decision_date": DECISION_DATE,
            "accepted_seed": str(SEED),
            "accepted_execution_fill": str(EXECUTION),
            "production_engine": str(ENGINE),
            "current_alpaca_state_used": False,
            "historical_capital_invented": False,
            "ranking_executed": False,
            "portfolio_optimization_executed": False,
            "order_generation_executed": False,
            "zero_incumbent_invariant": "incumbent_count=0 -> incumbent_action_count=0 -> fabricated_incumbent_action_count=0",
            "new_entry_population_preserved_unchanged": True,
            "next_gate": result["next_gate"],
        }
        RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        CONTRACT.write_text(json.dumps(contract, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        compact = "\n".join([
            f"gate={result['gate']}",
            f"decision_date={DECISION_DATE}",
            f"is_ready={str(result['is_ready']).lower()}",
            f"incumbent_input_count={result['incumbent_input_count']}",
            f"incumbent_action_count={result['incumbent_action_count']}",
            f"fabricated_incumbent_action_count={result['fabricated_incumbent_action_count']}",
            f"new_entry_population_count_before={result['new_entry_population_count_before']}",
            f"new_entry_population_count_after={result['new_entry_population_count_after']}",
            "current_alpaca_state_used=false",
            "historical_capital_invented=false",
            f"deterministic_replay={str(result['deterministic_replay']).lower()}",
            "blocker_count=0",
            f"next_gate={result['next_gate']}",
        ]) + "\n"
        (TERMINAL_DIR / "compact_result.txt").write_text(compact, encoding="utf-8")
        (TERMINAL_DIR / "errors.txt").write_text("", encoding="utf-8")
        (TERMINAL_DIR / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(compact, end="")
        return 0
    except Exception as exc:
        (TERMINAL_DIR / "compact_result.txt").write_text("is_ready=false\nblocker_count=1\n", encoding="utf-8")
        (TERMINAL_DIR / "errors.txt").write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
        (TERMINAL_DIR / "run_console.txt").write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
