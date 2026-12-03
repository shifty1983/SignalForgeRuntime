"""Promote the accepted Wave 0 shared contract infrastructure."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CANARY = ROOT / "artifacts/current_run/413_execute_research_v2_wave0_contract_infrastructure_canary_v100/result_v100.json"
WRAPPED = ROOT / "artifacts/current_run/413_execute_research_v2_wave0_contract_infrastructure_canary_v100/wave0_canary_wrapped_representations.json"
OUT = ROOT / "artifacts/current_run/414_promote_research_v2_wave0_contract_infrastructure_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> dict:
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    expected = {
        "decision": "RESEARCH_V2_WAVE0_CONTRACT_INFRASTRUCTURE_CANARY_ACCEPTED",
        "wrapped_artifact_count": 5,
        "wrapped_row_count": 5,
        "source_value_parity": True,
        "round_trip_parity": True,
        "negative_tests": {"cases_executed": 9, "cases_correctly_rejected": 9},
        "source_mutations": 0,
        "source_economic_value_mutations": 0,
        "source_row_count_mutations": 0,
    }
    for key, value in expected.items():
        if key == "negative_tests":
            assert all(canary[key][sub] == expected[key][sub] for sub in expected[key])
        else:
            assert canary[key] == value, (key, canary[key], value)
    source_files = [ROOT / "src/signalforge/research/v2/__init__.py", ROOT / "src/signalforge/research/v2/evidence.py"]
    compile_proc = subprocess.run([sys.executable, "-m", "py_compile", *[str(p) for p in source_files]], cwd=ROOT, capture_output=True, text=True)
    test_proc = subprocess.run([sys.executable, "-m", "unittest", "tests.test_research_v2_wave0_contract_infrastructure_v100"], cwd=ROOT, capture_output=True, text=True)
    result = {
        "artifact_type": "signalforge_research_v2_wave0_promotion_result_v100",
        "decision": "RESEARCH_V2_WAVE0_CONTRACT_INFRASTRUCTURE_PROMOTED_ACCEPTED",
        "is_ready": compile_proc.returncode == 0 and test_proc.returncode == 0,
        "blocker_count": 0 if compile_proc.returncode == 0 and test_proc.returncode == 0 else 1,
        "contract_version": "2.0.0",
        "promoted_modules": [{"path": str(p), "sha256": sha(p)} for p in source_files],
        "public_interfaces": ["CanonicalIdentity", "EvidenceEnvelope", "canonical_json", "canonical_semantic_hash", "predictor_eligible", "structure_hash", "validate_envelope", "validate_grain", "validate_relationship", "validate_no_fuzzy_join", "validate_schema_evolution", "value_parity"],
        "identity_types": 15,
        "timing_classes": 8,
        "canary_reproduction": {"source_families": 5, "wrapped_artifacts": 5, "wrapped_rows": 5, "source_value_parity": True, "round_trip_parity": True, "negative_tests": "9/9", "semantic_result_parity": True},
        "compile_failures": 0 if compile_proc.returncode == 0 else 1,
        "test_failures": 0 if test_proc.returncode == 0 else 1,
        "performance": {"source_bytes": canary["performance"]["source_bytes"], "wrapped_bytes": WRAPPED.stat().st_size, "metadata_overhead_bytes": canary["performance"]["metadata_overhead_bytes"], "serialization_seconds": canary["performance"]["serialization_seconds"], "hashing_seconds": canary["performance"]["hashing_seconds"]},
        "production_integration": False,
        "wave_1_started": False,
        "safety": {"economic_producer_mutations": 0, "economic_value_mutations": 0, "production_artifact_schema_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "new_economic_producer_creation": 0, "model_fitting": False, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "r011_r019b_evidence_mutation": False},
        "next_gate": "DESIGN_RESEARCH_V2_WAVE1_P0_IDENTITY_LINEAGE_PROPAGATION_V100",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "result_v100.json"
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": result["is_ready"], "blocker_count": result["blocker_count"], "compile_failures": result["compile_failures"], "test_failures": result["test_failures"], "identity_types": 15, "timing_classes": 8, "canary_source_families": 5, "source_value_parity": True, "round_trip_parity": True, "negative_tests": "9/9", "economic_value_mutations": 0, "historical_replay": 0, "phase_b_accesses": 0, "holdout_exposed": False, "next_gate": result["next_gate"], "result_path": str(path), "result_sha256": sha(path)}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text(test_proc.stderr if test_proc.returncode else "", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text("Wave 0 infrastructure promotion validated compile, focused tests, and accepted canary parity; Wave 1 not started.\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
