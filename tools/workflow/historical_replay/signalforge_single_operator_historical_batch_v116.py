from __future__ import annotations

"""Hash-bound v115 status and Zstandard-retention compatibility successor."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v115 as predecessor
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v114 as forecast_compat


SCHEMA = "signalforge_historical_batch_runtime_transition_v116"
FILENAME = "batch_runtime_transition_v116.json"
ADAPTER_PATH = Path(__file__).resolve()
ROOT = Path(__file__).resolve().parents[3]
PARENT_FILENAME = predecessor.FILENAME


def _sha(path: Path) -> str:
    return batch._sha256(Path(path))


def _canonical(value: Any) -> str:
    return batch._canonical_sha(value)


def _read_canonical(path: Path, label: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise batch.BatchError(label + "_MISSING_OR_LINKED")
    value = json.loads(path.read_text(encoding="utf-8"))
    supplied = value.get("canonical_sha256")
    body = dict(value)
    body.pop("canonical_sha256", None)
    if supplied != _canonical(body):
        raise batch.BatchError(label + "_CANONICAL_DIGEST_MISMATCH")
    return value


def _load_parent(root: Path, *, verify_prefix: bool = False):
    root = Path(root).resolve()
    manifest = batch._read_manifest(root)
    v115_record = _read_canonical(root / PARENT_FILENAME, "V115_TRANSITION")
    v114_record = _read_canonical(root / forecast_compat.FILENAME, "V114_TRANSITION")
    v112 = predecessor.v112
    v113 = predecessor.v113
    v112_record = predecessor._read_canonical(root / v112.FILENAME, "V115_V112")
    if (_sha(root / v112.FILENAME) != forecast_compat.V112_PHYSICAL_SHA256 or
            v112_record.get("canonical_sha256") != forecast_compat.V112_CANONICAL_SHA256 or
            v112_record.get("schema") != v112.SCHEMA or
            v112_record.get("parent_transition_physical_sha256") != v112.PARENT_PHYSICAL_SHA256 or
            v112_record.get("parent_transition_canonical_sha256") != v112.PARENT_CANONICAL_SHA256):
        raise batch.BatchError("V116_V112_CHAIN_INVALID")
    plan_path = Path(v115_record.get("campaign_plan_path", "")).resolve()
    if (plan_path.is_symlink() or not plan_path.is_file() or
            _sha(plan_path) != v115_record.get("campaign_plan_physical_sha256") or
            Path(manifest.get("campaign_plan", {}).get("path", "")).resolve() != plan_path):
        raise batch.BatchError("V116_CAMPAIGN_PLAN_PHYSICAL_BINDING_INVALID")
    # Follow v113: load the frozen plan while the plan-owning v100 controller
    # is selected, then return to the v103 successor for execution.
    plan, _rows = v113._load_plan(root, manifest)
    if (plan.get("campaign_id") != manifest.get("batch_id") or
            plan.get("campaign_manifest_canonical_sha256") != v115_record.get("campaign_plan_canonical_sha256") or
            manifest.get("campaign_plan", {}).get("physical_sha256") != v115_record.get("campaign_plan_physical_sha256") or
            manifest.get("campaign_plan", {}).get("canonical_sha256") != v115_record.get("campaign_plan_canonical_sha256")):
        raise batch.BatchError("V116_CAMPAIGN_PLAN_CANONICAL_BINDING_INVALID")
    v113_record = predecessor._read_canonical(root / v113.FILENAME, "V115_V113")
    v113_verified = v113._verify_record(root, plan, v112_record, v113_record)
    forecast_compat._verify_record(root, manifest, plan, v112_record, plan_path,
                                   v113_verified, v114_record)
    predecessor._verify_record(root, manifest, plan, v112_record, v113_verified,
                               v114_record, v115_record)
    return manifest, plan, v114_record, v115_record


def _record(root: Path, manifest: dict[str, Any], plan: dict[str, Any],
            v114_record: dict[str, Any], v115_record: dict[str, Any]) -> dict[str, Any]:
    prefix_count = v115_record.get("completed_prefix_count")
    prefix_last = v115_record.get("completed_prefix_last_date")
    prefix_sha = v115_record.get("completed_prefix_evidence_canonical_sha256")
    if (prefix_count != 785 or prefix_last != "2026-08-21" or
            prefix_sha != "b19a413366a539cf99354c2e34f7d7862e25ec8aed84d5239874aa6c1ab87152"):
        raise batch.BatchError("V116_ACCEPTED_PREFIX_BINDING_INVALID")
    parent_path = root / PARENT_FILENAME
    return {
        "schema": SCHEMA,
        "batch_root": str(root.resolve()),
        "campaign_id": manifest.get("batch_id"),
        "campaign_plan_path": v115_record.get("campaign_plan_path"),
        "campaign_plan_physical_sha256": v115_record.get("campaign_plan_physical_sha256"),
        "campaign_plan_canonical_sha256": v115_record.get("campaign_plan_canonical_sha256"),
        "parent_transition_path": str(parent_path.resolve()),
        "parent_transition_physical_sha256": _sha(parent_path),
        "parent_transition_canonical_sha256": v115_record.get("canonical_sha256"),
        "predecessor_adapter_path": str(Path(predecessor.__file__).resolve()),
        "predecessor_adapter_sha256": _sha(Path(predecessor.__file__).resolve()),
        "v114_transition_canonical_sha256": v114_record.get("canonical_sha256"),
        "v114_stage04_verifier_path": str(Path(forecast_compat.__file__).resolve()),
        "v114_stage04_verifier_sha256": _sha(Path(forecast_compat.__file__).resolve()),
        "retention_module_path": str(Path(retention.__file__).resolve()),
        "retention_module_sha256": _sha(Path(retention.__file__).resolve()),
        "completed_prefix_count": prefix_count,
        "completed_prefix_last_date": prefix_last,
        "completed_prefix_evidence_canonical_sha256": prefix_sha,
        "tail_source_bindings": v115_record.get("tail_source_bindings"),
        "retention_stage04_bridge": "PATCH_ONLY_V100_RETENTION_EXPECTED_OUTPUTS_THROUGH_V114_TAIL_VERIFIER",
        "processing_started": False,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }


def _verify_record(root: Path, manifest: dict[str, Any], plan: dict[str, Any],
                   v114_record: dict[str, Any], v115_record: dict[str, Any],
                   value: dict[str, Any]) -> None:
    expected = _record(root, manifest, plan, v114_record, v115_record)
    fields = (
        "schema", "batch_root", "campaign_id", "campaign_plan_path",
        "campaign_plan_physical_sha256", "campaign_plan_canonical_sha256",
        "parent_transition_path", "parent_transition_physical_sha256",
        "parent_transition_canonical_sha256", "predecessor_adapter_path",
        "predecessor_adapter_sha256", "v114_transition_canonical_sha256",
        "v114_stage04_verifier_path", "v114_stage04_verifier_sha256",
        "retention_module_path", "retention_module_sha256", "completed_prefix_count",
        "completed_prefix_last_date", "completed_prefix_evidence_canonical_sha256",
        "tail_source_bindings", "retention_stage04_bridge", "processing_started",
    )
    if any(value.get(key) != expected.get(key) for key in fields):
        raise batch.BatchError("V116_BINDING_INVALID")
    body = dict(value)
    supplied = body.pop("canonical_sha256", None)
    if supplied != _canonical(body):
        raise batch.BatchError("V116_CANONICAL_DIGEST_MISMATCH")


def _load_and_verify(root: Path, *, verify_prefix: bool = False):
    root = Path(root).resolve()
    manifest, plan, v114_record, v115_record = _load_parent(root, verify_prefix=verify_prefix)
    value = _read_canonical(root / FILENAME, "V116_TRANSITION")
    _verify_record(root, manifest, plan, v114_record, v115_record, value)
    return manifest, plan, v114_record, v115_record, value


def _construct(root: Path) -> dict[str, Any]:
    root = forecast_compat.history.ensure_owned_root(Path(root))
    with batch._controller_lock():
        manifest = batch._read_manifest(root)
        if manifest.get("active_process") and forecast_compat.history.process_is_same(manifest["active_process"]):
            raise batch.BatchError("V116_REQUIRES_STOPPED_CAMPAIGN")
        manifest, plan, v114_record, v115_record = _load_parent(root)
        target = root / FILENAME
        if target.exists() or target.is_symlink():
            raise batch.BatchError("V116_TRANSITION_TARGET_COLLISION")
        value = _record(root, manifest, plan, v114_record, v115_record)
        value["canonical_sha256"] = _canonical(value)
        batch._atomic_json(target, value)
        _verify_record(root, manifest, plan, v114_record, v115_record,
                       _read_canonical(target, "V116_TRANSITION"))
        return value


def _install_retention_stage04_bridge(transition: dict[str, Any]):
    original = retention.single._expected_stage_outputs

    def expected(stage: int, engine_root: Path) -> list[Path]:
        try:
            return original(stage, engine_root)
        except retention.single.WorkflowError as exc:
            if stage != 4 or str(exc) != "STAGE_04_FROZEN_FORECAST_REUSE_UNVERIFIED":
                raise
            run_root = Path(engine_root).resolve().parent
            ledger = retention.single._read_ledger(run_root)
            return forecast_compat._validate_generated_tail_forecast(
                engine_root, str(ledger.get("decision_date")), transition
            )

    retention.single._expected_stage_outputs = expected
    return original


def _install_compatibility(transition: dict[str, Any]):
    original_v103 = forecast_compat._install_stage04_verifier(transition)
    original_v100 = _install_retention_stage04_bridge(transition)
    original_batch_single = batch.single
    original_plan_loader = batch._load_campaign_plan
    batch.single = forecast_compat.history

    # v113 established this loader context: the immutable plan was qualified
    # against its frozen v100 owner; runtime work uses the v103 successor.
    def plan_loader(path: Path, *args: Any, **kwargs: Any):
        selected = batch.single
        batch.single = predecessor.v113.frozen_plan_single
        try:
            return original_plan_loader(path, *args, **kwargs)
        finally:
            batch.single = selected

    batch._load_campaign_plan = plan_loader

    def restore() -> None:
        batch._load_campaign_plan = original_plan_loader
        batch.single = original_batch_single
        retention.single._expected_stage_outputs = original_v100
        forecast_compat.history._expected_stage_outputs = original_v103

    return restore


def _process_state(manifest: dict[str, Any]) -> dict[str, Any]:
    controller = manifest.get("active_process")
    controller_alive = bool(controller and forecast_compat.history.process_is_same(controller))
    candidates = {manifest.get("active_date")} if manifest.get("active_date") else set()
    candidates.update(row.get("date") for row in manifest.get("dates", []) if row.get("status") == "RUNNING")
    checked: list[dict[str, Any]] = []
    worker_alive = False
    for date_value in sorted(value for value in candidates if value):
        run_root = Path(manifest["batch_root"]) / f"run_{date_value}"
        for filename in ("operator.lock.json", "workflow_ledger_v100.json"):
            path = run_root / filename
            if not path.is_file() or path.is_symlink():
                continue
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
                identity = item.get("process_identity") if filename == "operator.lock.json" else item.get("active_process")
                alive = bool(identity and forecast_compat.history.process_is_same(identity))
                worker_alive = worker_alive or alive
                checked.append({"date": date_value, "evidence": filename, "identity_present": bool(identity),
                                "process_alive": alive, "released_utc": item.get("released_utc")})
            except (OSError, json.JSONDecodeError):
                checked.append({"date": date_value, "evidence": filename, "identity_present": None,
                                "process_alive": None, "evidence_error": "UNREADABLE"})
    return {
        "controller_process_alive": controller_alive,
        "date_worker_process_alive": worker_alive,
        "any_campaign_process_alive": controller_alive or worker_alive,
        "active_date": manifest.get("active_date"),
        "checked_date_process_evidence": checked,
    }


def _batch_status(root: Path, transition: dict[str, Any]) -> dict[str, Any]:
    restore = _install_compatibility(transition)
    try:
        result = batch.batch_status(Path(root).resolve())
        manifest = batch._read_manifest(Path(root).resolve())
        result["campaign_process_state"] = _process_state(manifest)
        result["retention_failure"] = manifest.get("retention_failure")
        result["retention_blocked"] = manifest.get("status") in {"RETENTION_BLOCKED", "RETENTION_INTERRUPTED"}
        result["completed_verified_date_count"] = sum(row.get("status") == "COMPLETE_VERIFIED" for row in result["dates"])
        result["pending_date_count"] = sum(row.get("status") == "PENDING" for row in result["dates"])
        return result
    finally:
        restore()


def _resume(argv: list[str], root: Path, v114_record: dict[str, Any]) -> int:
    restore = _install_compatibility(v114_record)
    try:
        return predecessor._resume(argv)
    finally:
        restore()


def _recover_retention(root: Path, date_value: str, v114_record: dict[str, Any]) -> dict[str, Any]:
    if date_value not in forecast_compat.TAIL_DATES:
        raise batch.BatchError("V116_RETENTION_RECOVERY_DATE_NOT_AUTHORIZED")
    root = Path(root).resolve()
    restore = _install_compatibility(v114_record)
    try:
        with batch._controller_lock():
            manifest = batch._read_manifest(root)
            if _process_state(manifest)["any_campaign_process_alive"]:
                raise batch.BatchError("V116_RETENTION_RECOVERY_REQUIRES_STOPPED_CAMPAIGN")
            failure = manifest.get("retention_failure") or {}
            if failure.get("date") != date_value:
                raise batch.BatchError("V116_RETENTION_FAILURE_DATE_MISMATCH")
            row = next((item for item in manifest.get("dates", []) if item.get("date") == date_value), None)
            if not row or row.get("status") != "COMPLETE_VERIFIED":
                raise batch.BatchError("V116_RETENTION_RECOVERY_REQUIRES_COMPLETE_DATE")
            run_root = root / f"run_{date_value}"
            batch._apply_completed_retention(root, manifest, row, run_root)
            receipt = run_root / retention.ZSTD_RECEIPT_NAME
            journal = run_root / retention.ZSTD_JOURNAL_NAME
            retirement = run_root / retention.RAW_RETIREMENT_JOURNAL_NAME
            prior_failure = manifest.get("retention_failure")
            manifest.setdefault("recovery_history", []).append({
                "action": "V116_STAGE04_RETENTION_COMPATIBILITY_RECOVERED",
                "observed_status": "RETENTION_BLOCKED",
                "observed_retention_failure": prior_failure,
                "date": date_value,
                "receipt_sha256": _sha(receipt),
                "archive_journal_sha256": _sha(journal),
                "raw_retirement_journal_sha256": _sha(retirement),
                "recovered_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            })
            manifest["retention_failure"] = None
            manifest["active_date"] = None
            manifest["active_process"] = None
            manifest["status"] = "INTERRUPTED"
            batch._write_manifest(root, manifest)
            return {
                "decision": "AUGUST_24_RETENTION_RECOVERED_WITH_VERIFIED_ZSTD_AND_RAW_RETIREMENT",
                "date": date_value,
                "date_status": row.get("status"),
                "receipt_path": str(receipt.resolve()),
                "receipt_sha256": _sha(receipt),
                "archive_journal_sha256": _sha(journal),
                "raw_retirement_journal_sha256": _sha(retirement),
                "raw_removal_performed": row.get("storage_retention", {}).get("raw_removal_performed"),
                "campaign_status": manifest.get("status"),
                "active_date": manifest.get("active_date"),
                "next_pending_dates": [item["date"] for item in manifest["dates"] if item.get("status") == "PENDING"],
            }
    finally:
        restore()


def main(argv: list[str] | None = None) -> int:
    argsv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("bind-runtime-transition-v116", "batch-status", "recover-retention", "resume-batch"))
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--date")
    args = parser.parse_args(argsv)
    root = Path(args.output_root).resolve()
    try:
        if args.command == "bind-runtime-transition-v116":
            value = _construct(root)
            result = {"decision": "V116_STATUS_AND_RETENTION_COMPATIBILITY_BOUND",
                      "completed_prefix_count": value["completed_prefix_count"],
                      "adapter_sha256": _sha(ADAPTER_PATH), "canonical_sha256": value["canonical_sha256"],
                      "transition_path": str(root / FILENAME), "processing_started": False}
            print(json.dumps(result, sort_keys=True))
            return 0
        _manifest, _plan, _v114_record, _v115_record, _value = _load_and_verify(root)
        if args.command == "batch-status":
            print(json.dumps(_batch_status(root, _v114_record), sort_keys=True))
            return 0
        if args.command == "recover-retention":
            if not args.date:
                raise batch.BatchError("V116_RETENTION_RECOVERY_DATE_REQUIRED")
            print(json.dumps(_recover_retention(root, args.date, _v114_record), sort_keys=True))
            return 0
        return _resume(argsv, root, _v114_record)
    except Exception as exc:
        print(json.dumps({"decision": "BLOCKED", "error_type": type(exc).__name__, "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
