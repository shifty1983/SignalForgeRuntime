from __future__ import annotations

"""Append-only Stage 04 strict-prior fallback verification for the final dates."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v113 as predecessor
from tools.workflow.historical_replay import signalforge_single_operator_history_v103 as history
from tools.workflow.historical_replay import canonical_full_range_historical_decision_data_orchestrator_v102 as orchestrator


SCHEMA = "signalforge_historical_batch_runtime_transition_v114"
FILENAME = "batch_runtime_transition_v114.json"
PARENT_FILENAME = predecessor.FILENAME
PARENT_SCHEMA = predecessor.SCHEMA
PARENT_PHYSICAL_SHA256 = "c0a8efc26a8fde801e987eebd398857b3c84e8b93b339b70668ae9ed894eaf56"
PARENT_CANONICAL_SHA256 = "9fa8a8f02c4041f36c299343e69895b7b15c5d51e6d8e718d338d2b406c4730b"
V112_FILENAME = "batch_runtime_transition_v112.json"
V112_PHYSICAL_SHA256 = "6411c683f3137eb03eb40266e877595ea0cdc0b1d281ef588d106a21dda7fb44"
V112_CANONICAL_SHA256 = "f04904da22329a6a84956487852099c4e7a423af162dc712d58ce1cb5f452336"
TAIL_DATES = ("2026-08-24", "2026-08-25", "2026-08-26")
FORBIDDEN_DATE = "2026-08-27"
PREFIX_COUNT = 785
PLAN_REL = predecessor.PLAN_REL
ROOT = Path(__file__).resolve().parents[3]
ADAPTER_PATH = Path(__file__).resolve()
FORECAST_STAGE_PATH = ROOT / "src/signalforge/engines/forecasting/forecast_stage_v100.py"
NATIVE_FORECAST_PATH = ROOT / "src/signalforge/engines/forecasting/historical_native_horizon_ramp_adapter_v100.py"
CALIBRATED_ENGINE_PATH = ROOT / "src/signalforge/engines/forecasting/calibrated_multi_target.py"
FORECAST_HISTORY_PATH = orchestrator.FORECAST_HISTORY_PATH.resolve()
STATE_HISTORY_PATH = orchestrator.STATE_PATH.resolve()
REGIME_HISTORY_PATH = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_support/fred_regime/fred_regime_pipeline/signalforge_fred_regime_pipeline.json"
MODEL_MAP_PATH = ROOT / "artifacts/target_specific_forecast_refinement_v147_20260822T104703Z/target_specific_forecast_model_map_v147.json"
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)
EXPECTED_SYMBOL_COUNT = 193
EXPECTED_FORECAST_ROWS = EXPECTED_SYMBOL_COUNT * len(EXPECTED_HORIZONS)
_ORIGINAL_EXPECTED_STAGE_OUTPUTS = history._expected_stage_outputs


def _sha(path: Path) -> str:
    return batch._sha256(Path(path))


def _canonical(value: Any) -> str:
    return batch._canonical_sha(value)


def _read_canonical(path: Path, code: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise batch.BatchError(code + "_MISSING_OR_LINKED")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise batch.BatchError(code + "_INVALID") from exc
    if not isinstance(value, dict):
        raise batch.BatchError(code + "_INVALID")
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical(value):
        raise batch.BatchError(code + "_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _forecast_runtime_inventory() -> dict[str, dict[str, str]]:
    paths = {
        "orchestrator": orchestrator.__file__,
        "forecast_history": FORECAST_HISTORY_PATH,
        "state_history": STATE_HISTORY_PATH,
        "forecast_stage": FORECAST_STAGE_PATH,
        "native_forecast_adapter": NATIVE_FORECAST_PATH,
        "calibrated_forecast_engine": CALIBRATED_ENGINE_PATH,
        "regime_history": REGIME_HISTORY_PATH,
        "model_map": MODEL_MAP_PATH,
    }
    result = {}
    for name, raw_path in paths.items():
        path = Path(raw_path).resolve()
        if path.is_symlink() or not path.is_file():
            raise batch.BatchError("V114_FORECAST_SOURCE_MISSING_OR_LINKED:" + name)
        result[name] = {"path": str(path), "sha256": _sha(path)}
    return result


def _load_chain(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], Path, dict[str, Any]]:
    root = Path(root).resolve()
    manifest = batch._read_manifest(root)
    parent_path = root / V112_FILENAME
    parent = _read_canonical(parent_path, "V114_PARENT_V112")
    if (_sha(parent_path) != V112_PHYSICAL_SHA256 or parent.get("canonical_sha256") != V112_CANONICAL_SHA256 or
            parent.get("schema") != "signalforge_historical_batch_runtime_transition_v112"):
        raise batch.BatchError("V114_PARENT_V112_BINDING_INVALID")
    plan_path = Path((manifest.get("campaign_plan") or {}).get("path", "")).resolve()
    if plan_path != (Path.cwd() / PLAN_REL).resolve() or not plan_path.is_file() or plan_path.is_symlink():
        raise batch.BatchError("V114_CAMPAIGN_PLAN_PATH_INVALID")
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    supplied = plan.pop("campaign_manifest_canonical_sha256", None)
    if supplied != _canonical(plan):
        raise batch.BatchError("V114_CAMPAIGN_PLAN_DIGEST_INVALID")
    plan["campaign_manifest_canonical_sha256"] = supplied
    if (manifest.get("campaign_plan", {}).get("physical_sha256") != _sha(plan_path) or
            manifest.get("campaign_plan", {}).get("canonical_sha256") != supplied):
        raise batch.BatchError("V114_PROGRESS_PLAN_BINDING_INVALID")
    v113_path = root / PARENT_FILENAME
    v113 = _read_canonical(v113_path, "V114_PARENT_V113")
    if (_sha(v113_path) != PARENT_PHYSICAL_SHA256 or v113.get("canonical_sha256") != PARENT_CANONICAL_SHA256 or
            v113.get("schema") != PARENT_SCHEMA or v113.get("parent_transition_physical_sha256") != V112_PHYSICAL_SHA256 or
            v113.get("parent_transition_canonical_sha256") != V112_CANONICAL_SHA256):
        raise batch.BatchError("V114_PARENT_V113_BINDING_INVALID")
    minimal_plan = {"campaign_id": plan.get("campaign_id"),
                    "campaign_manifest_canonical_sha256": supplied}
    # This validates the exact v113 adapter/controller binding and its 785-date
    # prefix digest without rewriting or rebaselining accepted evidence.
    predecessor._verify_record(root, minimal_plan, parent, v113)
    return manifest, plan, parent, plan_path, v113


def _tail_bindings(parent: dict[str, Any]) -> list[dict[str, Any]]:
    rows = parent.get("tail_date_bindings")
    if not isinstance(rows, list) or [x.get("date") for x in rows] != list(TAIL_DATES):
        raise batch.BatchError("V114_PARENT_TAIL_BINDINGS_INVALID")
    result = []
    for row in rows:
        successor = row.get("successor_source_identity") or {}
        sources = successor.get("sources") or {}
        if sources.get("controller") != _sha(Path(history.__file__).resolve()):
            raise batch.BatchError("V114_TAIL_CONTROLLER_BINDING_INVALID:" + str(row.get("date")))
        result.append({
            "date": row["date"],
            "manifest_path": row.get("manifest_path"),
            "manifest_sha256": row.get("manifest_sha256"),
            "manifest_payload_identity": row.get("manifest_payload_identity"),
            "successor_source_fingerprint": successor.get("fingerprint"),
            "successor_source_identity_sha256": _canonical(successor),
        })
    return result


def _record(root: Path, manifest: dict[str, Any], plan: dict[str, Any], parent: dict[str, Any],
            plan_path: Path, v113: dict[str, Any]) -> dict[str, Any]:
    inventory = _forecast_runtime_inventory()
    prefix_digest = v113.get("completed_prefix_evidence_canonical_sha256")
    if (v113.get("completed_prefix_count") != PREFIX_COUNT or
            v113.get("completed_prefix_last_date") != "2026-08-21" or
            prefix_digest != parent.get("completed_prefix_evidence_canonical_sha256")):
        raise batch.BatchError("V114_COMPLETED_PREFIX_INVALID")
    progress = manifest.get("dates", [])
    statuses = {row.get("date"): row.get("status") for row in progress[-3:]}
    if (manifest.get("status") != "FAILED" or manifest.get("active_process") is not None or
            len(progress) != 788 or statuses != {TAIL_DATES[0]: "FAILED", TAIL_DATES[1]: "PENDING", TAIL_DATES[2]: "PENDING"} or
            FORBIDDEN_DATE in {row.get("date") for row in progress} or
            sum(row.get("status") == "COMPLETE_VERIFIED" for row in progress) != PREFIX_COUNT):
        raise batch.BatchError("V114_CAMPAIGN_PROGRESS_STATE_INVALID")
    return {
        "schema": SCHEMA,
        "campaign_id": plan.get("campaign_id"),
        "batch_root": str(root.resolve()),
        "campaign_plan_path": str(plan_path.resolve()),
        "campaign_plan_physical_sha256": _sha(plan_path),
        "campaign_plan_canonical_sha256": plan.get("campaign_manifest_canonical_sha256"),
        "parent_transition_path": str((root / PARENT_FILENAME).resolve()),
        "parent_transition_physical_sha256": PARENT_PHYSICAL_SHA256,
        "parent_transition_canonical_sha256": PARENT_CANONICAL_SHA256,
        "v112_transition_path": str((root / V112_FILENAME).resolve()),
        "v112_transition_physical_sha256": V112_PHYSICAL_SHA256,
        "v112_transition_canonical_sha256": V112_CANONICAL_SHA256,
        "completed_prefix_count": PREFIX_COUNT,
        "completed_prefix_last_date": "2026-08-21",
        "completed_prefix_evidence_canonical_sha256": prefix_digest,
        "tail_dates": list(TAIL_DATES),
        "tail_source_bindings": _tail_bindings(parent),
        "predecessor_batch_adapter_path": str(Path(predecessor.__file__).resolve()),
        "predecessor_batch_adapter_sha256": _sha(Path(predecessor.__file__).resolve()),
        "successor_batch_adapter_path": str(ADAPTER_PATH),
        "successor_batch_adapter_sha256": _sha(ADAPTER_PATH),
        "single_date_controller_path": str(Path(history.__file__).resolve()),
        "single_date_controller_sha256": _sha(Path(history.__file__).resolve()),
        "forecast_fallback_runtime_inventory": inventory,
        "stage04_policy": "STRICT_PRIOR_DECISION_DATE_FALLBACK_FOR_TAIL_ONLY",
        "frozen_reuse_policy_preserved": True,
        "right_censored_outcome_policy_preserved": True,
        "forbidden_date": FORBIDDEN_DATE,
        "storage_floor_bytes": 75 * 1024**3,
        "processing_started": False,
        "created_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }


def _verify_record(root: Path, manifest: dict[str, Any], plan: dict[str, Any], parent: dict[str, Any],
                   plan_path: Path, v113: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
    current_inventory = _forecast_runtime_inventory()
    checks = (
        value.get("schema") == SCHEMA,
        value.get("campaign_id") == plan.get("campaign_id"),
        Path(value.get("batch_root", "")).resolve() == root.resolve(),
        Path(value.get("campaign_plan_path", "")).resolve() == plan_path.resolve(),
        value.get("campaign_plan_physical_sha256") == _sha(plan_path),
        value.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"),
        Path(value.get("parent_transition_path", "")).resolve() == (root / PARENT_FILENAME).resolve(),
        value.get("parent_transition_physical_sha256") == _sha(root / PARENT_FILENAME) == PARENT_PHYSICAL_SHA256,
        value.get("parent_transition_canonical_sha256") == v113.get("canonical_sha256") == PARENT_CANONICAL_SHA256,
        Path(value.get("v112_transition_path", "")).resolve() == (root / V112_FILENAME).resolve(),
        value.get("v112_transition_physical_sha256") == _sha(root / V112_FILENAME) == V112_PHYSICAL_SHA256,
        value.get("v112_transition_canonical_sha256") == parent.get("canonical_sha256") == V112_CANONICAL_SHA256,
        value.get("completed_prefix_count") == PREFIX_COUNT == v113.get("completed_prefix_count"),
        value.get("completed_prefix_last_date") == v113.get("completed_prefix_last_date") == "2026-08-21",
        value.get("completed_prefix_evidence_canonical_sha256") == v113.get("completed_prefix_evidence_canonical_sha256"),
        value.get("tail_dates") == list(TAIL_DATES),
        value.get("tail_source_bindings") == _tail_bindings(parent),
        Path(value.get("predecessor_batch_adapter_path", "")).resolve() == Path(predecessor.__file__).resolve(),
        value.get("predecessor_batch_adapter_sha256") == _sha(Path(predecessor.__file__).resolve()),
        Path(value.get("successor_batch_adapter_path", "")).resolve() == ADAPTER_PATH,
        value.get("successor_batch_adapter_sha256") == _sha(ADAPTER_PATH),
        Path(value.get("single_date_controller_path", "")).resolve() == Path(history.__file__).resolve(),
        value.get("single_date_controller_sha256") == _sha(Path(history.__file__).resolve()),
        value.get("forecast_fallback_runtime_inventory") == current_inventory,
        value.get("stage04_policy") == "STRICT_PRIOR_DECISION_DATE_FALLBACK_FOR_TAIL_ONLY",
        value.get("frozen_reuse_policy_preserved") is True,
        value.get("right_censored_outcome_policy_preserved") is True,
        value.get("forbidden_date") == FORBIDDEN_DATE,
        value.get("storage_floor_bytes") == 75 * 1024**3,
        value.get("processing_started") is False,
    )
    if not all(checks):
        raise batch.BatchError("V114_BINDING_INVALID")
    return value


def _load_and_verify(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    manifest, plan, parent, plan_path, v113 = _load_chain(root)
    value = _read_canonical(Path(root).resolve() / FILENAME, "V114_TRANSITION")
    _verify_record(Path(root).resolve(), manifest, plan, parent, plan_path, v113, value)
    return manifest, plan, value


def _validate_forecast_file(path: Path, decision_date: str, expected_sha256: str | None = None) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise history.WorkflowError("STAGE_04_FALLBACK_FORECAST_MISSING_OR_LINKED")
    actual_sha = _sha(path)
    if expected_sha256 is not None and actual_sha != expected_sha256:
        raise history.WorkflowError("STAGE_04_FALLBACK_FORECAST_HASH_MISMATCH")
    rows = []
    try:
        with path.open("r", encoding="utf-8-sig") as stream:
            for line in stream:
                if line.strip():
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError("row is not an object")
                    rows.append(row)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise history.WorkflowError("STAGE_04_FALLBACK_FORECAST_INVALID_JSONL") from exc
    keys = [(str(row.get("symbol", "")).upper(), int(row.get("horizon_days", 0))) for row in rows]
    if (len(rows) != EXPECTED_FORECAST_ROWS or
            any(row.get("decision_date") != decision_date for row in rows) or
            len({str(row.get("symbol", "")).upper() for row in rows}) != EXPECTED_SYMBOL_COUNT or
            set(int(row.get("horizon_days", 0)) for row in rows) != set(EXPECTED_HORIZONS) or
            len(set(keys)) != EXPECTED_FORECAST_ROWS or
            any((row.get("provenance") or {}).get("chronology_rule") != "target_end_strictly_before_decision_as_of" or
                (row.get("provenance") or {}).get("engine") != "CalibratedMultiTargetForecastingEngine" or
                (row.get("provenance") or {}).get("engine_version") != "1.4.8" for row in rows)):
        raise history.WorkflowError("STAGE_04_FALLBACK_FORECAST_SCOPE_OR_CHRONOLOGY_INVALID")
    return {"sha256": actual_sha, "bytes": path.stat().st_size, "row_count": len(rows),
            "symbol_count": EXPECTED_SYMBOL_COUNT, "horizons": list(EXPECTED_HORIZONS),
            "decision_date": decision_date}


def _validate_generated_tail_forecast(engine_root: Path, decision_date: str,
                                      transition: dict[str, Any]) -> list[Path]:
    if decision_date not in TAIL_DATES or decision_date == FORBIDDEN_DATE:
        raise history.WorkflowError("STAGE_04_FALLBACK_DATE_NOT_AUTHORIZED")
    engine_root = Path(engine_root).resolve()
    run_root = engine_root.parent
    ledger = history._read_ledger(run_root)
    if (ledger.get("run_root") != str(run_root) or ledger.get("engine_root") != str(engine_root) or
            ledger.get("decision_date") != decision_date):
        raise history.WorkflowError("STAGE_04_FALLBACK_RUN_IDENTITY_INVALID")
    manifest_path, payload, manifest_sha = history._date_manifest(decision_date)
    if (ledger.get("source_manifest") != str(manifest_path.resolve()) or
            ledger.get("source_manifest_sha256") != manifest_sha or
            ledger.get("manifest_payload_identity") != history.canonical_sha(payload)):
        raise history.WorkflowError("STAGE_04_FALLBACK_DATE_MANIFEST_BINDING_INVALID")
    orchestrator.validate_right_censored_candidate_manifest(decision_date, payload, 13)
    identity = ledger.get("source_identity") or {}
    sources = identity.get("sources") or {}
    inventory = transition.get("forecast_fallback_runtime_inventory") or {}
    source_checks = {
        "controller": _sha(Path(history.__file__).resolve()),
        "orchestrator": inventory.get("orchestrator", {}).get("sha256"),
        "forecast_history": inventory.get("forecast_history", {}).get("sha256"),
        "state_history": inventory.get("state_history", {}).get("sha256"),
        "stage_04_FORECAST": inventory.get("forecast_stage", {}).get("sha256"),
        "date_source_manifest": manifest_sha,
    }
    if any(sources.get(key) != expected for key, expected in source_checks.items()):
        raise history.WorkflowError("STAGE_04_FALLBACK_SOURCE_IDENTITY_MISMATCH")
    marker_path = engine_root / "04_FORECAST.COMPLETE.json"
    output_path = engine_root / "forecast.jsonl"
    if marker_path.is_symlink() or not marker_path.is_file():
        raise history.WorkflowError("STAGE_04_FALLBACK_MARKER_MISSING_OR_LINKED")
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise history.WorkflowError("STAGE_04_FALLBACK_MARKER_INVALID") from exc
    if marker != {"result_type": "dict", "status": "COMPLETE"}:
        raise history.WorkflowError("STAGE_04_FALLBACK_MARKER_CONTRACT_INVALID")
    verified = _validate_forecast_file(output_path, decision_date)
    opportunity_path = engine_root / "05_OPPORTUNITY.COMPLETE.json"
    if opportunity_path.is_symlink():
        raise history.WorkflowError("STAGE_04_FALLBACK_OPPORTUNITY_BINDING_INVALID")
    if opportunity_path.is_file():
        try:
            opportunity = json.loads(opportunity_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise history.WorkflowError("STAGE_04_FALLBACK_OPPORTUNITY_BINDING_INVALID") from exc
        forecast = opportunity.get("forecast_input") or {}
        if (opportunity.get("decision_date") != decision_date or opportunity.get("is_ready") is not True or
                opportunity.get("forecast_to_opportunity_physical_provenance") is not True or
                Path(forecast.get("path", "")).resolve() != output_path.resolve() or
                forecast.get("sha256") != verified["sha256"] or
                forecast.get("row_count") != EXPECTED_FORECAST_ROWS or
                forecast.get("wrong_decision_date_row_count") != 0 or
                forecast.get("duplicate_symbol_horizon_count") != 0):
            raise history.WorkflowError("STAGE_04_FALLBACK_OPPORTUNITY_BINDING_INVALID")
    return [marker_path, output_path]


def _install_stage04_verifier(transition: dict[str, Any]):
    original = history._expected_stage_outputs

    def expected(stage: int, engine_root: Path) -> list[Path]:
        try:
            return original(stage, engine_root)
        except history.WorkflowError as exc:
            if stage != 4 or str(exc) != "STAGE_04_FROZEN_FORECAST_REUSE_UNVERIFIED":
                raise
            run_root = Path(engine_root).resolve().parent
            ledger = history._read_ledger(run_root)
            return _validate_generated_tail_forecast(engine_root, str(ledger.get("decision_date")), transition)

    history._expected_stage_outputs = expected
    return original


def _construct(root: Path) -> dict[str, Any]:
    root = history.ensure_owned_root(Path(root))
    with batch._controller_lock():
        manifest, plan, parent, plan_path, v113 = _load_chain(root)
        active = manifest.get("active_process")
        if active and history.process_is_same(active):
            raise batch.BatchError("V114_REQUIRES_STOPPED_CAMPAIGN")
        target = root / FILENAME
        if target.exists() or target.is_symlink():
            raise batch.BatchError("V114_TRANSITION_TARGET_COLLISION")
        record = _record(root, manifest, plan, parent, plan_path, v113)
        record["canonical_sha256"] = _canonical(record)
        batch._atomic_json(target, record)
        return _load_and_verify(root)[2]


def _resume(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("resume-batch",))
    parser.add_argument("--output-root", required=True)
    args = parser.parse_args(argv)
    _manifest, _plan, transition = _load_and_verify(Path(args.output_root).resolve())
    original = _install_stage04_verifier(transition)
    try:
        return predecessor._resume(argv)
    finally:
        history._expected_stage_outputs = original


def main(argv: list[str] | None = None) -> int:
    argsv = list(sys.argv[1:] if argv is None else argv)
    if not argsv:
        print("usage: bind-runtime-transition-v114 --output-root PATH | resume-batch --output-root PATH", file=sys.stderr)
        return 2
    if argsv[0] == "bind-runtime-transition-v114":
        parser = argparse.ArgumentParser()
        parser.add_argument("command")
        parser.add_argument("--output-root", required=True)
        args = parser.parse_args(argsv)
        value = _construct(Path(args.output_root))
        print(json.dumps({"decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_V114_BOUND",
                          "schema": value["schema"], "completed_prefix_count": value["completed_prefix_count"],
                          "tail_dates": value["tail_dates"],
                          "adapter_sha256": value["successor_batch_adapter_sha256"],
                          "forecast_policy": value["stage04_policy"],
                          "canonical_sha256": value["canonical_sha256"],
                          "transition_path": str(Path(args.output_root).resolve() / FILENAME),
                          "processing_started": False}, sort_keys=True))
        return 0
    if argsv[0] == "resume-batch":
        return _resume(argsv)
    if argsv[0] in {"batch-status", "batch-cleanup-report"}:
        return predecessor.batch.main(argsv)
    print("unsupported command for v114 successor adapter", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
