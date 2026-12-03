"""Apply and validate the bounded V101 bootstrap classification repair."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import py_compile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "artifacts/current_run/492_repair_d_plus_1_v101_bootstrap_failure_classification_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
TARGET = ROOT / "tools/workflow/historical_replay/execute_d_plus_1_source_access_preflight_v101.py"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))


def load_target():
    spec = importlib.util.spec_from_file_location("v101_classifier_repair_test", TARGET)
    if spec is None or spec.loader is None:
        raise RuntimeError("V101 runner could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ConnectError(Exception):
    pass


def main() -> None:
    PACKAGE.mkdir(parents=True, exist_ok=True)
    text = TARGET.read_text(encoding="utf-8-sig")
    expected = 'return "TCP_CONNECTION_FAILURE"'
    assert expected in text
    assert 'return "GRPC_SERVICE_UNAVAILABLE"' not in text[text.index("def classify_bootstrap"):text.index("def top_replace")]
    py_compile.compile(str(TARGET), doraise=True)
    mod = load_target()
    classifier = mod.classify_bootstrap(None, ConnectError("[WinError 10061] actively refused it"))
    assert classifier == "TCP_CONNECTION_FAILURE"
    result = {
        "artifact_type": "signalforge_d_plus_1_v101_bootstrap_classification_repair_v100",
        "gate": "REPAIR_D_PLUS_1_V101_BOOTSTRAP_FAILURE_CLASSIFICATION_V100",
        "is_ready": True,
        "decision": "D_PLUS_1_V101_BOOTSTRAP_FAILURE_CLASSIFICATION_REPAIRED",
        "blocker_count": 0,
        "previous_failure_classification": "GRPC_SERVICE_UNAVAILABLE",
        "corrected_failure_classification": classifier,
        "classification_logic_defect_found": True,
        "repair_required": True,
        "repair_performed": True,
        "target_file": str(TARGET.relative_to(ROOT)).replace("\\", "/"),
        "target_sha256": sha(TARGET),
        "targeted_tests_run": ["py_compile V101 runner", "bootstrap classifier ConnectError boundary test"],
        "targeted_tests_passed": True,
        "full_regression_run": False,
        "provider_request_executed": False,
        "provider_reached": False,
        "frozen_manifest_changed": False,
        "retry_scope_changed": False,
        "canonical_files_changed": False,
        "performance_recomputed": False,
        "safe_to_retry_single_request_preflight": False,
        "root_cause": "V101 bootstrap exception classifier conflated pre-request authentication transport refusal with provider service unavailability.",
        "recommended_next_gate": "PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101",
        "note": "No V101 preflight, option request, recovery, or downstream replay was executed by this repair gate.",
    }
    write(PACKAGE / "result_v100.json", result)
    write(PACKAGE / "validation_v100.json", {"target_sha256": sha(TARGET), "compile_passed": True, "classifier_boundary_test_passed": True, "provider_requests_executed": 0})
    members = {p.name: sha(p) for p in sorted(PACKAGE.iterdir()) if p.is_file() and p.name != "package_manifest_v100.json"}
    write(PACKAGE / "package_manifest_v100.json", {"members": members})
    result["package_sha256"] = sha(PACKAGE / "package_manifest_v100.json")
    write(PACKAGE / "result_v100.json", result)
    compact = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=True)}" for k, v in result.items()) + "\nresult_artifact: " + str((PACKAGE / "result_v100.json").relative_to(ROOT)).replace("\\", "/") + "\n"
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_bytes(compact.encode("utf-8"))
    (TERM / "errors.txt").write_bytes(b"")
    (TERM / "run_console.txt").write_bytes(("Gate: REPAIR_D_PLUS_1_V101_BOOTSTRAP_FAILURE_CLASSIFICATION_V100\nDecision: D_PLUS_1_V101_BOOTSTRAP_FAILURE_CLASSIFICATION_REPAIRED\nNo V101 preflight or option request executed.\nNext gate: PREFLIGHT_THETADATA_SOURCE_ACCESS_FOR_FROZEN_D_PLUS_1_RECOVERY_V101\n").encode("utf-8"))
    print(compact)


if __name__ == "__main__":
    main()
