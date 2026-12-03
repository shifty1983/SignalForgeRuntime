from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import uuid
from typing import Any, Iterator

from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as single
from tools.workflow.historical_replay import historical_volume_budget_v100 as volume_budget


SCHEMA = "signalforge_single_operator_historical_batch_v100"
CAMPAIGN_SCHEMA = "signalforge_standard_ready_historical_stage02_13_campaign_manifest_v107"
CAMPAIGN_SCHEMA_ZSTD = "signalforge_standard_ready_historical_stage02_13_campaign_manifest_v108"
CAMPAIGN_SCHEMA_ZSTD_V110 = "signalforge_standard_ready_historical_stage02_13_campaign_manifest_v110"
ZSTD_COMPRESSION_POLICY = "ZSTD_LEVEL3_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V101"
RUNTIME_TRANSITION_SCHEMA = "signalforge_historical_batch_runtime_transition_v100"
RUNTIME_TRANSITION_FILENAME = "batch_runtime_transition_v100.json"
RUNTIME_TRANSITION_V101_SCHEMA = "signalforge_historical_batch_runtime_transition_v101"
RUNTIME_TRANSITION_V101_FILENAME = "batch_runtime_transition_v101.json"
RUNTIME_TRANSITION_V102_SCHEMA = "signalforge_historical_batch_runtime_transition_v102"
RUNTIME_TRANSITION_V102_FILENAME = "batch_runtime_transition_v102.json"
RUNTIME_TRANSITION_V103_SCHEMA = "signalforge_historical_batch_runtime_transition_v103"
RUNTIME_TRANSITION_V103_FILENAME = "batch_runtime_transition_v103.json"
RUNTIME_TRANSITION_V104_SCHEMA = "signalforge_historical_batch_runtime_transition_v104"
RUNTIME_TRANSITION_V104_FILENAME = "batch_runtime_transition_v104.json"
RUNTIME_TRANSITION_V105_SCHEMA = "signalforge_historical_batch_runtime_transition_v105"
RUNTIME_TRANSITION_V105_FILENAME = "batch_runtime_transition_v105.json"
RUNTIME_TRANSITION_V106_SCHEMA = "signalforge_historical_batch_runtime_transition_v106"
RUNTIME_TRANSITION_V106_FILENAME = "batch_runtime_transition_v106.json"
RUNTIME_TRANSITION_V107_SCHEMA = "signalforge_historical_batch_runtime_transition_v107"
RUNTIME_TRANSITION_V107_FILENAME = "batch_runtime_transition_v107.json"
PREVIOUS_TRANSITION_CONTROLLER_SHA256 = "8f9fec8b28b0e75834544b2e5eda3b320110b7dedc7edcfe1849d730f8993aa0"
PREVIOUS_TRANSITION_V101_CONTROLLER_SHA256 = "2471ba140280af32c7290786359c72f8106798448681546be3d6c2700ec4e262"
BATCH_CONTROLLER_REL = "tools/workflow/historical_replay/signalforge_single_operator_historical_batch_v100.py"
GUARDED_WRITER_REL = "tools/workflow/historical_replay/guarded_stage_output_writer_v101.py"
SINGLE_DATE_CONTROLLER_REL = "tools/workflow/historical_replay/signalforge_single_operator_history_v100.py"
GLOBAL_LOCK_PATH = single.RUNS_ROOT / ".historical_batch_controller.lock"
CAPACITY_REQUIRED = single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES
FULL_CAMPAIGN_START = "2023-07-07"
ISOLATED_DATES = (
    "2023-06-27", "2023-06-28", "2023-06-29", "2023-06-30",
    "2023-07-03", "2023-07-05", "2023-07-06",
)
DATE_SPECIFIC_SOURCE_KEYS = {"date_source_manifest", "date_surface_authority", "date_accepted_forecast"}
# These two historical replay control modules gained an optional storage-guard
# callback after the seven isolated reference runs.  The transition is allowed
# only from the exact identities recorded in those run ledgers; all calculation
# engine and input identities must remain byte-identical.
CONTROL_ONLY_SOURCE_KEYS = {"controller", "orchestrator"}
ISOLATED_RUN_CONTROL_PREDECESSOR = {
    "controller": "319ae6676e84406feee615f19881d7e4d2a796c564321d808b16dd597b98b6b3",
    "orchestrator": "3872c267686f198534c7bbb2371167c7f426895cd4d87e63a81abac4a51b7e44",
}
ACCEPTED_PREFIX_REFERENCE = Path(
    "artifacts/current_run/sustain103_v112_june27_preparation/batches/"
    "sustain103-june27-canary/accepted_prefix_reference_v110.json"
)


class BatchError(RuntimeError):
    pass


def _now() -> str:
    return single.now()


def _sha256(path: Path) -> str:
    return single.sha256(path)


def _canonical_sha(value: Any) -> str:
    return single.canonical_sha(value)


def _directory_bytes(root: Path) -> int:
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


def _date_ranges(values: list[str]) -> list[dict[str, str]]:
    ranges: list[list[str]] = []
    for value in sorted(values):
        if not ranges or (date.fromisoformat(value) - date.fromisoformat(ranges[-1][1])).days != 1:
            ranges.append([value, value])
        else:
            ranges[-1][1] = value
    return [{"start": first, "end": last} for first, last in ranges]


def _inventory_classification(value_date: str, status: str, accepted_dates: set[str],
                               isolated_dates: set[str], campaign_end: str) -> str:
    if value_date in accepted_dates:
        return "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY"
    if value_date in isolated_dates:
        return "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED"
    if status == "READY_FOR_FULL_MATERIALIZATION" and value_date < FULL_CAMPAIGN_START:
        return "PRE_START_READY_SOURCE_DATES_OUT_OF_SCOPE"
    if FULL_CAMPAIGN_START <= value_date <= campaign_end and status == "READY_FOR_FULL_MATERIALIZATION":
        return "PENDING_FULL_CAMPAIGN"
    if status == "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE":
        return "BLOCKED_SOURCE_EVIDENCE"
    return "SOURCE_CALENDAR_NOT_READY_OR_OUTSIDE_CAMPAIGN"


def _verified_prefix_reference(path: Path) -> tuple[dict[str, Any], str, str]:
    from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception

    path = Path(path).resolve()
    if path.is_symlink() or not path.is_file():
        raise BatchError("ACCEPTED_PREFIX_REFERENCE_MISSING_OR_LINKED")
    envelope = json.loads(path.read_text(encoding="utf-8-sig"))
    prefix = envelope.get("prefix_reference")
    dates = prefix.get("accepted_dates") if isinstance(prefix, dict) else None
    if (not isinstance(prefix, dict) or not isinstance(dates, list) or
            envelope.get("sha256") != _canonical_sha(prefix) or
            prefix.get("accepted_date_count") != 443 or len(dates) != 443 or
            len(set(dates)) != 443 or dates != sorted(dates) or
            dates[0] != "2021-09-08" or dates[-1] != "2023-06-26" or
            prefix.get("prefix_sha256") != exception.ACCEPTED_PREFIX_SHA256 or
            prefix.get("outputs_copied") is not False or
            prefix.get("successor_lease_owns_prefix") is not False or
            prefix.get("successor_accounting_includes_prefix") is not False or
            prefix.get("successor_checkpoint_contains_prefix") is not False):
        raise BatchError("ACCEPTED_PREFIX_REFERENCE_CONTRACT_INVALID")
    return prefix, _sha256(path), envelope["sha256"]


def _verified_control_only_transition(date_value: str, historical: dict[str, Any],
                                     current: dict[str, Any]) -> dict[str, Any]:
    if set(historical) != set(current):
        raise BatchError("ISOLATED_RUN_SOURCE_KEY_SET_CHANGED:" + date_value)
    changed = sorted(key for key in historical if historical[key] != current[key])
    if (changed != sorted(CONTROL_ONLY_SOURCE_KEYS) or
            {key: historical.get(key) for key in CONTROL_ONLY_SOURCE_KEYS} != ISOLATED_RUN_CONTROL_PREDECESSOR or
            any(historical[key] != current[key] for key in historical if key not in CONTROL_ONLY_SOURCE_KEYS)):
        raise BatchError("ISOLATED_RUN_ENGINE_OR_SHARED_SOURCE_IDENTITY_MISMATCH:" + date_value)
    return {
        "schema": "signalforge_isolated_control_only_source_transition_v100",
        "classification": "CONTROL_ONLY_STORAGE_GUARD_CALLBACK_ADDITION",
        "changed_source_keys": changed,
        "historical_shared_source_identity": dict(historical),
        "current_shared_source_identity": dict(current),
        "historical_controller_sha256": historical["controller"],
        "current_controller_sha256": current["controller"],
        "historical_orchestrator_sha256": historical["orchestrator"],
        "current_orchestrator_sha256": current["orchestrator"],
        "all_other_shared_source_identities_unchanged": True,
        "historical_outputs_reclassified": False,
    }


def _verified_isolated_run(date_value: str, run_root: Path, source_manifest_sha256: str,
                          *, compress_completed_jsonl: bool = False,
                          current_shared_source_identity: dict[str, Any] | None = None) -> dict[str, Any]:
    run_root = Path(run_root).resolve()
    if run_root.is_symlink() or not run_root.is_dir():
        raise BatchError("ISOLATED_VERIFIED_RUN_MISSING_OR_LINKED:" + date_value)
    snapshot = _date_snapshot(run_root, date_value, source_manifest_sha256)
    if snapshot.get("status") != "COMPLETE_VERIFIED" or len(snapshot.get("stage_statuses", {})) != 12 or any(
        value != "COMPLETE_VERIFIED" for value in snapshot["stage_statuses"].values()
    ):
        raise BatchError("ISOLATED_RUN_NOT_ALL_STAGES_VERIFIED:" + date_value)
    ledger = single._read_ledger(run_root)
    sources = ledger.get("source_identity", {}).get("sources")
    if not isinstance(sources, dict):
        raise BatchError("ISOLATED_RUN_SOURCE_IDENTITY_MISSING:" + date_value)
    historical_shared = {key: value for key, value in sources.items() if key not in DATE_SPECIFIC_SOURCE_KEYS}
    transition = None
    if current_shared_source_identity is not None:
        transition = _verified_control_only_transition(
            date_value, historical_shared, current_shared_source_identity)
    return {
        "date": date_value,
        "run_root": str(run_root),
        "ledger_path": str(run_root / "workflow_ledger_v100.json"),
        "ledger_physical_sha256": snapshot["ledger_sha256"],
        "ledger_canonical_sha256": snapshot["ledger_canonical_sha256"],
        "source_manifest_sha256": source_manifest_sha256,
        "shared_execution_source_identity": historical_shared,
        "control_only_source_transition": transition,
        "stage_count": len(snapshot["stage_statuses"]),
        "stage_output_requirements": snapshot["stage_outputs"],
        "output_reference_count": snapshot["output_reference_count"],
        "artifact_inventory": [
            {**item, "cleanup_eligibility": (
                "LOSSLESS_NTFS_COMPRESSION_AFTER_COMPLETE_VERIFIED" if compress_completed_jsonl and
                Path(item["path"]).suffix.lower() == ".jsonl" else
                "NOT_ELIGIBLE; VERIFIED ISOLATED OUTPUT OR CHECKPOINT"
            )}
            for item in snapshot["outputs"]
        ],
        "actual_storage_bytes_on_disk": _directory_bytes(run_root),
        "completion_class": "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED",
    }


def _unresolved_source_record(source_row: dict[str, Any]) -> dict[str, Any]:
    """Rebuild the exact read-only exception from the calendar and current bytes."""
    relative = source_row.get("path")
    if not isinstance(relative, str) or not relative:
        raise BatchError("UNRESOLVED_SOURCE_MANIFEST_PATH_INVALID:" + str(source_row.get("decision_date")))
    source_manifest_path = (single.ROOT / relative).resolve()
    actual_manifest_sha = _sha256(source_manifest_path) if source_manifest_path.is_file() and not source_manifest_path.is_symlink() else None
    try:
        source_manifest_payload = json.loads(source_manifest_path.read_text(encoding="utf-8-sig"))
        source_manifest_status = source_manifest_payload.get("status")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        source_manifest_status = "UNREADABLE"
    blockers = [
        item for item, condition in (
            ("SOURCE_MANIFEST_PHYSICAL_HASH_MISMATCH", actual_manifest_sha != source_row.get("sha256")),
            ("SOURCE_MANIFEST_REPORTS_GENUINE_SOURCE_GAP", source_manifest_status == "READY_WITH_GENUINE_SOURCE_GAP"),
            ("EXISTING_SINGLE_DATE_LOADER_REJECTS_ALTERNATE_READY_STATUS",
             source_row.get("status") != "READY_FOR_FULL_MATERIALIZATION"),
        ) if condition
    ]
    return {
        "date": source_row.get("decision_date"),
        "classification": "BLOCKED_SOURCE_EVIDENCE",
        "calendar_status": source_row.get("status"),
        "source_manifest_path": str(source_manifest_path),
        "calendar_expected_manifest_sha256": source_row.get("sha256"),
        "current_manifest_physical_sha256": actual_manifest_sha,
        "manifest_status": source_manifest_status,
        "alternate_source_binding": source_row.get("alternate_source_binding"),
        "blockers": blockers,
        "scheduled": False,
    }


def prepare_full_inventory_campaign_manifest(
    output_path: Path,
    *,
    accepted_prefix_reference_path: Path = ACCEPTED_PREFIX_REFERENCE,
    isolated_run_roots: dict[str, Path] | None = None,
    compress_completed_jsonl: bool = False,
    archive_completed_jsonl_zstd: bool = False,
    maximum_archive_bytes_per_date: int = 20 * 1024**3,
    remove_raw_after_archive: bool = False,
) -> dict[str, Any]:
    """Freeze source-calendar inventory and the bounded future campaign; never runs dates."""
    from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception

    output_path = Path(output_path).resolve()
    if compress_completed_jsonl and archive_completed_jsonl_zstd:
        raise BatchError("SELECT_ONLY_ONE_COMPLETED_OUTPUT_RETENTION_POLICY")
    if remove_raw_after_archive and not archive_completed_jsonl_zstd:
        raise BatchError("RAW_REMOVAL_REQUIRES_ZSTD_ARCHIVE_POLICY")
    if maximum_archive_bytes_per_date <= 0:
        raise BatchError("MAXIMUM_ARCHIVE_BYTES_PER_DATE_MUST_BE_POSITIVE")
    if output_path.exists() or output_path.is_symlink():
        raise BatchError("CAMPAIGN_MANIFEST_PATH_ALREADY_EXISTS")
    index_path = single.SOURCE_INDEX.resolve()
    if index_path.is_symlink() or not index_path.is_file():
        raise BatchError("HISTORICAL_SOURCE_CALENDAR_MISSING_OR_LINKED")
    index = json.loads(index_path.read_text(encoding="utf-8-sig"))
    source_rows = index.get("manifests")
    if not isinstance(source_rows, list):
        raise BatchError("HISTORICAL_SOURCE_CALENDAR_INVALID")
    dates = [row.get("decision_date") if isinstance(row, dict) else None for row in source_rows]
    if any(not isinstance(value, str) for value in dates) or len(set(dates)) != len(dates):
        raise BatchError("HISTORICAL_SOURCE_CALENDAR_DATE_OR_UNIQUENESS_INVALID")
    for value in dates:
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError(value)
        except ValueError as exc:
            raise BatchError("HISTORICAL_SOURCE_CALENDAR_DATE_INVALID:" + str(value)) from exc

    prefix, prefix_physical_sha, prefix_canonical_sha = _verified_prefix_reference(accepted_prefix_reference_path)
    accepted_dates = set(prefix["accepted_dates"])
    standard_ready = {row["decision_date"] for row in source_rows if row.get("status") == "READY_FOR_FULL_MATERIALIZATION"}
    if not accepted_dates.issubset(standard_ready):
        raise BatchError("ACCEPTED_PREFIX_DATES_NOT_PRESENT_IN_SOURCE_CALENDAR")
    if not accepted_dates.issubset(set(dates)):
        raise BatchError("ACCEPTED_PREFIX_DATE_MISSING_FROM_SOURCE_CALENDAR")
    isolated_run_roots = isolated_run_roots or {}
    missing_isolated = set(ISOLATED_DATES) - set(isolated_run_roots)
    if missing_isolated:
        raise BatchError("ISOLATED_RUN_BINDINGS_MISSING:" + ",".join(sorted(missing_isolated)))

    isolated: dict[str, dict[str, Any]] = {}
    first_manifest_path, first_payload, first_manifest_hash = single._date_manifest(FULL_CAMPAIGN_START)
    current_execution_identity = single._source_identity(first_manifest_path, first_manifest_hash)
    current_shared_sources = {key: value for key, value in current_execution_identity["sources"].items() if key not in DATE_SPECIFIC_SOURCE_KEYS}
    from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
    from tools.workflow.historical_replay import lossless_full_chain_storage_v100 as zstd_store
    from tools.workflow.historical_replay import guarded_stage_output_writer_v101 as guarded_writer
    storage_runtime_paths = {
        Path(__file__).resolve(), Path(volume_budget.__file__).resolve(),
        Path(retention.__file__).resolve(), Path(zstd_store.__file__).resolve(),
        Path(guarded_writer.__file__).resolve(),
    }
    storage_runtime_source_inventory = {
        path.relative_to(single.ROOT).as_posix(): {"path": str(path), "sha256": _sha256(path)}
        for path in sorted(storage_runtime_paths)
    }
    for date_value in ISOLATED_DATES:
        _manifest_path, _payload, source_hash = single._date_manifest(date_value)
        isolated[date_value] = _verified_isolated_run(
            date_value, isolated_run_roots[date_value], source_hash,
            compress_completed_jsonl=compress_completed_jsonl,
            current_shared_source_identity=current_shared_sources,
        )

    indexed = {row["decision_date"]: row for row in source_rows}
    if FULL_CAMPAIGN_START not in indexed:
        raise BatchError("CAMPAIGN_START_DATE_MISSING_FROM_SOURCE_CALENDAR")
    future_ready = sorted(
        value for value in standard_ready
        if value >= FULL_CAMPAIGN_START
    )
    if not future_ready:
        raise BatchError("NO_READY_DATES_IN_FULL_CAMPAIGN")
    campaign_end = future_ready[-1]
    pre_start = sorted(value for value in standard_ready if value < FULL_CAMPAIGN_START and value not in accepted_dates and value not in ISOLATED_DATES)
    rows_by_date: list[dict[str, Any]] = []
    pending_dates: list[dict[str, Any]] = []
    for source_row in sorted(source_rows, key=lambda item: item["decision_date"]):
        value = source_row["decision_date"]
        status = source_row["status"]
        row: dict[str, Any] = {
            "date": value,
            "source_calendar_status": status,
            "source_calendar_entry_canonical_sha256": _canonical_sha(source_row),
            "indexed_source_manifest_path": str((single.ROOT / source_row["path"]).resolve()) if isinstance(source_row.get("path"), str) else None,
            "indexed_source_manifest_sha256": source_row.get("sha256"),
            "indexed_source_manifest_physical_hash_verified_in_this_preparation": False,
        }
        classification = _inventory_classification(value, status, accepted_dates, set(ISOLATED_DATES), campaign_end)
        if classification == "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY":
            row.update({"classification": "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY", "scheduled": False,
                        "prefix_reference_physical_sha256": prefix_physical_sha,
                        "prefix_reference_canonical_sha256": prefix_canonical_sha,
                        "reconstruct_or_copy_outputs": False})
        elif classification == "PRE_START_READY_SOURCE_DATES_OUT_OF_SCOPE":
            row.update({"classification": "PRE_START_READY_SOURCE_DATES_OUT_OF_SCOPE", "scheduled": False,
                        "reason": "Ready source date predates the accepted-prefix start and is outside this campaign.",
                        "reconstruct_or_copy_outputs": False})
        elif classification == "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED":
            row.update({"classification": "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED", "scheduled": False,
                        "isolated_run": isolated[value], "reconstruct_or_copy_outputs": False})
        elif classification == "PENDING_FULL_CAMPAIGN":
            manifest_path, payload, manifest_hash = single._date_manifest(value)
            item = {"date": value, "calendar_status": status, "source_manifest": str(manifest_path.resolve()),
                    "source_manifest_sha256": manifest_hash, "source_payload_identity": _canonical_sha(payload)}
            row.update({"classification": "PENDING_FULL_CAMPAIGN", "scheduled": True,
                        "source_manifest": item["source_manifest"], "source_manifest_sha256": manifest_hash,
                        "source_payload_identity": item["source_payload_identity"],
                        "indexed_source_manifest_physical_hash_verified_in_this_preparation": True,
                        "reconstruct_or_copy_outputs": False})
            pending_dates.append(item)
        elif classification == "BLOCKED_SOURCE_EVIDENCE":
            row.update({"classification": "BLOCKED_SOURCE_EVIDENCE", "scheduled": False,
                        "reason": "Alternate source date has a conflicting manifest hash, genuine source gap, and unsupported loader status.",
                        "reconstruct_or_copy_outputs": False})
        else:
            row.update({"classification": "SOURCE_CALENDAR_NOT_READY_OR_OUTSIDE_CAMPAIGN", "scheduled": False,
                        "reconstruct_or_copy_outputs": False})
        rows_by_date.append(row)
    if [row["date"] for row in pending_dates] != future_ready:
        raise BatchError("CAMPAIGN_DATE_SELECTION_MISMATCH")
    expected_isolated = set(ISOLATED_DATES)
    if not expected_isolated.issubset(set(dates)):
        raise BatchError("ISOLATED_DATE_MISSING_FROM_SOURCE_CALENDAR")

    missing_calendar_dates: list[str] = []
    d = date.fromisoformat(FULL_CAMPAIGN_START)
    last = date.fromisoformat(campaign_end)
    while d <= last:
        if d.isoformat() not in indexed:
            missing_calendar_dates.append(d.isoformat())
        d = date.fromordinal(d.toordinal() + 1)
    sample_bytes = sorted(item["actual_storage_bytes_on_disk"] for item in isolated.values())
    max_observed = max(sample_bytes)
    per_date_budget = max_observed * 2
    retained_sample_bytes: list[int] = []
    if archive_completed_jsonl_zstd and remove_raw_after_archive:
        from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
        for date_value, binding in isolated.items():
            run_root = Path(binding["run_root"])
            receipt = retention.verify_zstd_retention(run_root, date_value, binding["source_manifest_sha256"])
            raw_alloc = sum(retention.allocated_bytes(Path(item["logical_path"]))
                            for item in receipt["files"] if Path(item["logical_path"]).exists())
            retained_sample_bytes.append(max(0, retention._directory_allocated(run_root) - raw_alloc))
    else:
        retained_sample_bytes = list(sample_bytes)
    retained_per_date_budget = max(retained_sample_bytes) * 2
    disk = shutil.disk_usage(output_path.parent if output_path.parent.exists() else Path.cwd())
    classifications: dict[str, int] = {}
    for row in rows_by_date:
        classifications[row["classification"]] = classifications.get(row["classification"], 0) + 1
    unresolved_rows = [row for row in source_rows
                       if row.get("status") == "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE"]
    if [row.get("decision_date") for row in unresolved_rows] != ["2026-08-27"]:
        raise BatchError("UNEXPECTED_ALTERNATE_SOURCE_DATE_INVENTORY")
    unresolved_source_dates = [_unresolved_source_record(row) for row in unresolved_rows]
    if any("SOURCE_MANIFEST_PHYSICAL_HASH_MISMATCH" not in row["blockers"] or
           "SOURCE_MANIFEST_REPORTS_GENUINE_SOURCE_GAP" not in row["blockers"]
           for row in unresolved_source_dates):
        raise BatchError("AUGUST_27_SOURCE_GAP_EVIDENCE_NOT_CONFIRMED")
    supported_calendar_statuses = {
        "READY_FOR_FULL_MATERIALIZATION",
        "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE",
    }
    unsupported_source_dates = [
        {"date": row["decision_date"], "status": row.get("status"),
         "source_calendar_entry_canonical_sha256": _canonical_sha(row)}
        for row in source_rows if row.get("status") not in supported_calendar_statuses
    ]
    alternate_dates = sorted(row["decision_date"] for row in source_rows
                             if row.get("status") == "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE")
    standard_scope_launchable = (
        not unsupported_source_dates and
        [item["date"] for item in pending_dates] == future_ready and
        [item["date"] for item in unresolved_source_dates] == alternate_dates
    )
    artifact_inventory: list[dict[str, Any]] = [
        {"path": str(index_path), "physical_sha256": _sha256(index_path), "bytes": index_path.stat().st_size,
         "classification": "AUTHORITATIVE_SOURCE_CALENDAR_INDEX", "cleanup_eligibility": "NOT_ELIGIBLE_WHILE_CAMPAIGN_OR_REFERENCES_EXIST"},
        {"path": str(Path(accepted_prefix_reference_path).resolve()), "physical_sha256": prefix_physical_sha,
         "canonical_sha256": prefix_canonical_sha, "bytes": Path(accepted_prefix_reference_path).stat().st_size,
         "classification": "ACCEPTED_PREFIX_REFERENCE_ONLY", "cleanup_eligibility": "NOT_ELIGIBLE; HISTORICAL_ACCEPTANCE_REFERENCE"},
    ]
    for unresolved_item in unresolved_source_dates:
        if unresolved_item.get("current_manifest_physical_sha256"):
            artifact_inventory.append({
                "date": unresolved_item["date"], "path": unresolved_item["source_manifest_path"],
                "physical_sha256": unresolved_item["current_manifest_physical_sha256"],
                "classification": "UNRESOLVED_CURRENT_SOURCE_MANIFEST_COPY",
                "expected_calendar_sha256": unresolved_item["calendar_expected_manifest_sha256"],
                "cleanup_eligibility": "NOT_ELIGIBLE; PRESERVE UNRESOLVED SOURCE EVIDENCE",
            })
    for row in rows_by_date:
        if row.get("indexed_source_manifest_path") and row.get("indexed_source_manifest_sha256"):
            artifact_inventory.append({
                "date": row["date"], "path": row["indexed_source_manifest_path"],
                "physical_sha256": row["indexed_source_manifest_sha256"],
                "physical_hash_verified_in_this_preparation": row["indexed_source_manifest_physical_hash_verified_in_this_preparation"],
                "classification": "DATE_SOURCE_MANIFEST_" + row["classification"],
                "cleanup_eligibility": "NOT_ELIGIBLE; SOURCE_PROVENANCE_INPUT",
            })
    for binding in isolated.values():
        artifact_inventory.append({"date": binding["date"], "path": binding["ledger_path"],
                                   "physical_sha256": binding["ledger_physical_sha256"],
                                   "classification": "PREEXISTING_ISOLATED_DATE_LEDGER",
                                   "cleanup_eligibility": "NOT_ELIGIBLE; VERIFIED ISOLATED EVIDENCE"})
        artifact_inventory.extend({"date": binding["date"], "path": output["path"], "physical_sha256": output["sha256"],
                                   "bytes": output["bytes"], "classification": "PREEXISTING_ISOLATED_STAGE_OUTPUT",
                                   "cleanup_eligibility": output["cleanup_eligibility"]}
                                  for output in binding["artifact_inventory"])
    retention_profile: dict[str, Any] = {}
    for stage in range(2, 14):
        stage_rows = [
            output
            for binding in isolated.values()
            for item in binding["stage_output_requirements"] if item["stage"] == stage
            for output in item["outputs"]
        ]
        retention_profile[str(stage)] = {
            "stage_name": single.STAGE_NAMES[stage],
            "sample_output_reference_count": len(stage_rows),
            "sample_output_bytes_by_reference": sum(output["bytes"] for output in stage_rows),
            "sample_unique_output_paths": len({output["path"] for output in stage_rows}),
            "required_by_original_completion_or_resume_validator": True,
            "retention": (
                "RETAIN LOGICAL CONTENT AND HASH; ZSTD LEVEL-3 ARCHIVE LEDGER-LISTED JSONL ONLY AFTER COMPLETE_VERIFIED"
                if archive_completed_jsonl_zstd else
                "RETAIN LOGICAL CONTENT AND HASH; NTFS COMPRESS LEDGER-LISTED JSONL ONLY AFTER COMPLETE_VERIFIED"
                if compress_completed_jsonl else
                "RETAIN; no deletion or compression under current validator contract"
            ),
        }
    manifest: dict[str, Any] = {
        "schema": CAMPAIGN_SCHEMA_ZSTD_V110 if archive_completed_jsonl_zstd else CAMPAIGN_SCHEMA,
        "campaign_id": ("standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110"
                        if archive_completed_jsonl_zstd else
                        "standard_ready_historical_stage02_13_from_2023-07-07_ntfs_v110"
                        if compress_completed_jsonl else
                        "standard_ready_historical_stage02_13_from_2023-07-07_v107"),
        "campaign_mode": "SEQUENTIAL_RESUMABLE_ISOLATED_HISTORICAL_REPLAY",
        "canonical_acceptance": False,
        "historical_payload_status": "UNRECOVERED / UNVERIFIED",
        "source_calendar_path": str(index_path),
        "source_calendar_sha256": _sha256(index_path),
        "campaign_controller_path": str(Path(__file__).resolve()),
        "campaign_controller_sha256": _sha256(Path(__file__)),
        "single_date_controller_path": str(Path(single.__file__).resolve()),
        "single_date_controller_sha256": _sha256(Path(single.__file__)),
        "powershell_entrypoint_path": str(Path(__file__).with_name("signalforge_single_operator_history_v100.ps1").resolve()),
        "powershell_entrypoint_sha256": _sha256(Path(__file__).with_name("signalforge_single_operator_history_v100.ps1")),
        "source_calendar_date_count": len(rows_by_date),
        "source_calendar_first_date": min(dates),
        "source_calendar_last_date": max(dates),
        "execution_shared_source_identity": current_shared_sources,
        "execution_shared_source_identity_canonical_sha256": _canonical_sha(current_shared_sources),
        "storage_runtime_source_inventory": storage_runtime_source_inventory,
        "zstandard_library_version": zstd_store.zstd.__version__,
        "accepted_prefix_reference_path": str(Path(accepted_prefix_reference_path).resolve()),
        "accepted_prefix_reference_physical_sha256": prefix_physical_sha,
        "accepted_prefix_reference_canonical_sha256": prefix_canonical_sha,
        "accepted_prefix_date_count": len(accepted_dates),
        "accepted_prefix_first_date": min(accepted_dates),
        "accepted_prefix_last_date": max(accepted_dates),
        "isolated_verified_runs": [isolated[value] for value in ISOLATED_DATES],
        "campaign_start_date": FULL_CAMPAIGN_START,
        "campaign_end_date": campaign_end,
        "campaign_date_count": len(pending_dates),
        "full_inventory_ready": not unresolved_source_dates and not unsupported_source_dates,
        "standard_ready_scope_launchable": standard_scope_launchable,
        "overall_source_calendar_complete": not unresolved_source_dates,
        "unresolved_source_date_count": len(unresolved_source_dates),
        "unresolved_source_dates": unresolved_source_dates,
        "unsupported_source_date_count": len(unsupported_source_dates),
        "unsupported_source_dates": unsupported_source_dates,
        "campaign_dates": pending_dates,
        "inventory_dates": rows_by_date,
        "artifact_inventory": artifact_inventory,
        "artifact_inventory_count": len(artifact_inventory),
        "classification_counts": classifications,
        "source_calendar_absent_date_count_within_campaign": len(missing_calendar_dates),
        "source_calendar_absent_date_ranges_within_campaign": _date_ranges(missing_calendar_dates),
        "storage_profile": {
            "sample_isolated_run_root_bytes_ascending": sample_bytes,
            "sample_isolated_run_root_mean_bytes": sum(sample_bytes) // len(sample_bytes),
            "observed_run_root_max_bytes": max_observed,
            "conservative_per_date_budget_bytes": per_date_budget,
            "conservative_retained_per_date_budget_bytes": retained_per_date_budget,
            "observed_mean_campaign_storage_estimate_bytes": (sum(sample_bytes) // len(sample_bytes)) * len(pending_dates),
            "estimated_campaign_storage_bytes": retained_per_date_budget * len(pending_dates),
            "disk_free_at_preparation_bytes": disk.free,
            "required_floor_plus_reserve_bytes": single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES,
            "requires_pause_when_free_below_bytes": single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES + per_date_budget,
            "capacity_check_before_each_date": True,
            "compression_policy": (
                ZSTD_COMPRESSION_POLICY if archive_completed_jsonl_zstd else
                "NTFS_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V100" if compress_completed_jsonl else "NONE"
            ),
            "compression_scope": "Direct unique ledger-listed .jsonl stage outputs only; external canonical source references, receipts, checkpoints, manifests, failures, and active dates are not archived.",
            "storage_policy": "C_VOLUME_MINIMUM_FREE_SPACE_FLOOR_ONLY_V101",
            "volume_baseline_policy": "CAPTURE_ON_RUNBATCH_AND_PRESERVE_ACROSS_RESUME_FOR_REPORTING_ONLY",
            "volume_baseline_measurement": "C_VOLUME_FREE_SPACE_DELTA_FROM_RUNBATCH_LAUNCH_BASELINE_V101_REPORTING_ONLY",
            "minimum_volume_free_bytes": volume_budget.DEFAULT_MINIMUM_FREE_BYTES,
            "maximum_archive_bytes_per_date": maximum_archive_bytes_per_date,
            "raw_removal_after_archive": bool(remove_raw_after_archive),
            "raw_removal_authority": "EXPLICIT_OPERATOR_OPT_IN_IN_IMMUTABLE_CAMPAIGN_PLAN" if remove_raw_after_archive else "DISABLED",
            "compression_updates_storage_forecast_from_measured_allocated_bytes": True,
            "compression_capacity_projection_status": "NOT_QUALIFIED_UNTIL_COMPLETED_CAMPAIGN_DATES_ARE_MEASURED",
            "conservative_campaign_estimate_basis": "UNCOMPRESSED_LOGICAL_RUN_ROOT_BUDGET; compression savings are not assumed",
            "automatic_deletion": False,
            "retention_profile_by_stage": retention_profile,
            "deletion_candidates": [],
            "deletion_proposal": None,
            "retention_basis": "The Zstandard receipt binds original ledger paths, logical hashes and lengths, external source identities, stage validation, and exact original workflow ledger. The verifier accepts missing raw JSONL only when every archive and receipt identity verifies; checkpoints and non-JSONL outputs remain raw.",
            "storage_pause_implication": "Retain all progress; ResumeBatch uses the original launch baseline and pauses before an operation unless current free space less its conservative reservation remains at or above the 75 GiB floor.",
        },
        "campaign_stop_conditions": ["source_or_output_hash_mismatch", "original_validator_failure", "capacity_pause", "operator_interrupt"],
        "superseded_non_executable_preparation_drafts": [
            {"path": "artifacts/current_run/operator_historical_runs/full_historical_campaign_20261111/full_historical_stage02_13_campaign_manifest_v100.json", "physical_sha256": "59a6222773427576eee46dfcc642674205f450ab84db305399701e5ed7cafe6b", "reason": "Superseded after out-of-scope ready-date classification reconciliation."},
            {"path": "artifacts/current_run/operator_historical_runs/full_historical_campaign_20261111/full_historical_stage02_13_campaign_manifest_v101.json", "physical_sha256": "684505c557028644077ab1017405a2e7370dddeafa318605b4dd69b0f7334d1c", "reason": "Superseded when shared production-engine source identities were added."},
            {"path": "artifacts/current_run/operator_historical_runs/full_historical_campaign_20261111/full_historical_stage02_13_campaign_manifest_v102.json", "physical_sha256": "9fb49c130f1be890d1863ac0a7ff8954ff5e7f8ee802b5ad8b6dcdf82ba994c8", "reason": "Superseded when full indexed manifest artifact inventory was added."},
            {"path": "artifacts/current_run/operator_historical_runs/full_historical_campaign_20261111/full_historical_stage02_13_campaign_manifest_v103.json", "physical_sha256": "81122c2e1f357820a6f2ebcc62f6c58e0b6127e20692b1e691516d736ea51e50", "reason": "Superseded when the alternate-source calendar gap and full-inventory execution guard were recorded."},
            {"path": "artifacts/current_run/operator_historical_runs/full_historical_campaign_20261111/full_historical_stage02_13_campaign_manifest_v105.json", "physical_sha256": "b645914ef955022991e0478f060b629db8c6faf3448006e3c0cfd6076bd0fdf4", "reason": "Superseded when the 2026-08-27 source-status and physical-hash blocker was recorded."},
        ],
        "created_utc": _now(),
    }
    manifest["campaign_manifest_canonical_sha256"] = _canonical_sha(manifest)
    _atomic_json(output_path, manifest)
    return manifest


def _runtime_transition_sidecar_present(root: Path) -> bool:
    return any((Path(root) / name).is_file() for name in (
        RUNTIME_TRANSITION_V101_FILENAME, RUNTIME_TRANSITION_V102_FILENAME,
        RUNTIME_TRANSITION_V103_FILENAME, RUNTIME_TRANSITION_V104_FILENAME,
        RUNTIME_TRANSITION_V105_FILENAME, RUNTIME_TRANSITION_V106_FILENAME,
        RUNTIME_TRANSITION_V107_FILENAME,
    ))


def _load_campaign_plan(path: Path, *, transition_root: Path | None = None,
                        transition_manifest: dict[str, Any] | None = None,
                        allow_transition_successor_preparation: bool = False,
                        allow_unbound_batch_controller: bool = False,
                        allow_unbound_guarded_writer: bool = False,
                        allow_unbound_single_date_controller: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    path = Path(path).resolve()
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_MANIFEST_MISSING_OR_LINKED")
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    supplied = value.pop("campaign_manifest_canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_MANIFEST_DIGEST_MISMATCH")
    value["campaign_manifest_canonical_sha256"] = supplied
    if value.get("schema") not in {CAMPAIGN_SCHEMA, CAMPAIGN_SCHEMA_ZSTD_V110} or value.get("canonical_acceptance") is not False:
        raise BatchError("CAMPAIGN_MANIFEST_IDENTITY_INVALID")
    if value.get("storage_profile", {}).get("compression_policy", "NONE") not in {
        "NONE", "NTFS_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V100", ZSTD_COMPRESSION_POLICY
    }:
        raise BatchError("CAMPAIGN_COMPRESSION_POLICY_UNSUPPORTED")
    if value.get("storage_profile", {}).get("compression_policy") == ZSTD_COMPRESSION_POLICY:
        if value.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("ZSTD_CAMPAIGN_SCHEMA_VERSION_MISMATCH")
        profile = value.get("storage_profile", {})
        if (profile.get("storage_policy") != "C_VOLUME_MINIMUM_FREE_SPACE_FLOOR_ONLY_V101" or
                profile.get("minimum_volume_free_bytes") != volume_budget.DEFAULT_MINIMUM_FREE_BYTES or
                profile.get("required_floor_plus_reserve_bytes") != CAPACITY_REQUIRED or
                "maximum_volume_growth_bytes" in profile or "maximum_disk_use_bytes" in profile):
            raise BatchError("CAMPAIGN_STORAGE_POLICY_INVALID")
        archive_maximum = value.get("storage_profile", {}).get("maximum_archive_bytes_per_date")
        if not isinstance(archive_maximum, int) or archive_maximum <= 0:
            raise BatchError("CAMPAIGN_MAXIMUM_ARCHIVE_BYTES_INVALID")
        if (value.get("storage_profile", {}).get("raw_removal_after_archive") is True and
                value.get("storage_profile", {}).get("automatic_deletion") is not False):
            raise BatchError("CAMPAIGN_RAW_REMOVAL_OPT_IN_CONTRACT_INVALID")
        expected_removal_authority = ("EXPLICIT_OPERATOR_OPT_IN_IN_IMMUTABLE_CAMPAIGN_PLAN"
                                      if value.get("storage_profile", {}).get("raw_removal_after_archive") is True else "DISABLED")
        if value.get("storage_profile", {}).get("raw_removal_authority") != expected_removal_authority:
            raise BatchError("CAMPAIGN_RAW_REMOVAL_AUTHORITY_INVALID")
    elif value.get("schema") == CAMPAIGN_SCHEMA_ZSTD:
        raise BatchError("ZSTD_CAMPAIGN_COMPRESSION_POLICY_MISSING")
    if _sha256(Path(value["source_calendar_path"])) != value.get("source_calendar_sha256"):
        raise BatchError("HISTORICAL_SOURCE_CALENDAR_CHANGED_SINCE_CAMPAIGN_PREPARATION")
    for path_key, hash_key in (
        ("campaign_controller_path", "campaign_controller_sha256"),
        ("single_date_controller_path", "single_date_controller_sha256"),
        ("powershell_entrypoint_path", "powershell_entrypoint_sha256"),
    ):
        source_path = Path(value[path_key]).resolve()
        if _sha256(source_path) != value.get(hash_key):
            if (path_key == "campaign_controller_path" and source_path == Path(__file__).resolve() and
                    (allow_unbound_batch_controller or transition_root is not None)):
                continue
            if (path_key == "single_date_controller_path" and source_path == Path(single.__file__).resolve() and
                    (allow_unbound_single_date_controller or
                     (transition_root is not None and _runtime_transition_sidecar_present(transition_root)))):
                continue
            raise BatchError("CAMPAIGN_RUNTIME_SOURCE_CHANGED:" + path_key)
    storage_inventory = value.get("storage_runtime_source_inventory")
    if not isinstance(storage_inventory, dict) or not storage_inventory:
        raise BatchError("CAMPAIGN_STORAGE_RUNTIME_SOURCE_INVENTORY_MISSING")
    for relative, record in storage_inventory.items():
        source_path = Path(record.get("path", ""))
        try:
            observed_relative = source_path.resolve().relative_to(single.ROOT.resolve()).as_posix()
        except ValueError as exc:
            raise BatchError("CAMPAIGN_STORAGE_RUNTIME_SOURCE_OUTSIDE_REPOSITORY:" + str(relative)) from exc
        batch_controller_source = relative == BATCH_CONTROLLER_REL and source_path.resolve() == Path(__file__).resolve()
        source_hash_changed = _sha256(source_path) != record.get("sha256") if source_path.is_file() else True
        unbound_controller_allowed = batch_controller_source and (allow_unbound_batch_controller or transition_root is not None)
        unbound_writer_allowed = relative == GUARDED_WRITER_REL and (allow_unbound_guarded_writer or transition_root is not None)
        if (relative != observed_relative or not source_path.is_file() or source_path.is_symlink() or
                (source_hash_changed and not (unbound_controller_allowed or unbound_writer_allowed))):
            raise BatchError("CAMPAIGN_STORAGE_RUNTIME_SOURCE_CHANGED:" + str(relative))
    prefix, physical, canonical = _verified_prefix_reference(Path(value["accepted_prefix_reference_path"]))
    if (physical != value.get("accepted_prefix_reference_physical_sha256") or
            canonical != value.get("accepted_prefix_reference_canonical_sha256") or
            len(prefix["accepted_dates"]) != value.get("accepted_prefix_date_count")):
        raise BatchError("ACCEPTED_PREFIX_CAMPAIGN_BINDING_CHANGED")
    index = json.loads(Path(value["source_calendar_path"]).read_text(encoding="utf-8-sig"))
    current = {row["decision_date"]: row for row in index["manifests"]}
    inventory = value.get("inventory_dates", [])
    if len(inventory) != value.get("source_calendar_date_count") or set(row["date"] for row in inventory) != set(current):
        raise BatchError("CAMPAIGN_INVENTORY_CALENDAR_MEMBERSHIP_MISMATCH")
    for row in inventory:
        source = current[row["date"]]
        if (_canonical_sha(source) != row.get("source_calendar_entry_canonical_sha256") or
                source.get("status") != row.get("source_calendar_status")):
            raise BatchError("CAMPAIGN_INVENTORY_CALENDAR_ENTRY_MISMATCH:" + row["date"])
    expected_prefix_dates = set(prefix["accepted_dates"])
    expected_isolated_dates = set(ISOLATED_DATES)
    for row in inventory:
        value_date = row["date"]
        status = current[value_date].get("status")
        expected_class = _inventory_classification(value_date, status, expected_prefix_dates,
                                                   expected_isolated_dates, value.get("campaign_end_date"))
        if (row.get("classification") != expected_class or
                row.get("scheduled") is not (expected_class == "PENDING_FULL_CAMPAIGN")):
            raise BatchError("CAMPAIGN_INVENTORY_CLASSIFICATION_MISMATCH:" + value_date)
        if expected_class == "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY" and row.get("reconstruct_or_copy_outputs") is not False:
            raise BatchError("ACCEPTED_PREFIX_NOT_REFERENCE_ONLY:" + value_date)
    pending = value.get("campaign_dates", [])
    if len(pending) != value.get("campaign_date_count") or not pending:
        raise BatchError("CAMPAIGN_PENDING_DATE_COUNT_INVALID")
    actual_counts: dict[str, int] = {}
    for row in inventory:
        actual_counts[row["classification"]] = actual_counts.get(row["classification"], 0) + 1
    if actual_counts != value.get("classification_counts"):
        raise BatchError("CAMPAIGN_CLASSIFICATION_COUNTS_MISMATCH")
    expected_pending_dates = sorted(
        value_date for value_date, source in current.items()
        if source.get("status") == "READY_FOR_FULL_MATERIALIZATION" and value_date >= value.get("campaign_start_date")
    )
    if (expected_pending_dates != [item.get("date") for item in pending] or
            not expected_pending_dates or value.get("campaign_end_date") != expected_pending_dates[-1]):
        raise BatchError("STANDARD_READY_CAMPAIGN_DATE_SET_MISMATCH")
    expected_source_artifacts = {
        (row.get("date"), row.get("indexed_source_manifest_path"), row.get("indexed_source_manifest_sha256"))
        for row in inventory if row.get("indexed_source_manifest_path") and row.get("indexed_source_manifest_sha256")
    }
    actual_source_artifacts = {
        (row.get("date"), row.get("path"), row.get("physical_sha256"))
        for row in value.get("artifact_inventory", []) if str(row.get("classification", "")).startswith("DATE_SOURCE_MANIFEST_")
    }
    if expected_source_artifacts != actual_source_artifacts or len(value.get("artifact_inventory", [])) != value.get("artifact_inventory_count"):
        raise BatchError("CAMPAIGN_ARTIFACT_INVENTORY_BINDING_MISMATCH")
    first_path, _first_payload, first_hash = single._date_manifest(FULL_CAMPAIGN_START)
    current_identity = single._source_identity(first_path, first_hash)
    current_shared_sources = {key: item for key, item in current_identity["sources"].items() if key not in DATE_SPECIFIC_SOURCE_KEYS}
    frozen_shared_sources = value.get("execution_shared_source_identity")
    shared_sources_match = (
        _canonical_sha(current_shared_sources) == value.get("execution_shared_source_identity_canonical_sha256") and
        current_shared_sources == frozen_shared_sources
    )
    single_controller_transition_only = (
        isinstance(frozen_shared_sources, dict) and isinstance(current_shared_sources, dict) and
        set(frozen_shared_sources) == set(current_shared_sources) and
        {key for key in frozen_shared_sources if frozen_shared_sources[key] != current_shared_sources[key]} == {"controller"} and
        frozen_shared_sources.get("controller") == value.get("single_date_controller_sha256") and
        current_shared_sources.get("controller") == _sha256(Path(value["single_date_controller_path"]).resolve())
    )
    allow_single_controller_transition = (
        allow_unbound_single_date_controller or
        (transition_root is not None and _runtime_transition_sidecar_present(transition_root))
    )
    if not shared_sources_match and not (allow_single_controller_transition and single_controller_transition_only):
        raise BatchError("CAMPAIGN_EXECUTION_SOURCE_IDENTITIES_CHANGED")
    current_pending: list[dict[str, Any]] = []
    for item in pending:
        source = current.get(item.get("date"))
        if source is None or source.get("status") != "READY_FOR_FULL_MATERIALIZATION":
            raise BatchError("CAMPAIGN_DATE_NO_LONGER_READY:" + str(item.get("date")))
        manifest_path, payload, physical_hash = single._date_manifest(item["date"])
        if (str(manifest_path.resolve()) != item.get("source_manifest") or
                physical_hash != item.get("source_manifest_sha256") or
                _canonical_sha(payload) != item.get("source_payload_identity")):
            raise BatchError("CAMPAIGN_SOURCE_MANIFEST_BINDING_CHANGED:" + item["date"])
        current_pending.append({**item, "calendar_status": source["status"]})
    if [item["date"] for item in pending] != sorted(item["date"] for item in pending):
        raise BatchError("CAMPAIGN_DATE_ORDER_INVALID")
    if value.get("historical_payload_status") != "UNRECOVERED / UNVERIFIED":
        raise BatchError("CAMPAIGN_HISTORICAL_EVIDENCE_STATUS_INVALID")
    unresolved = value.get("unresolved_source_dates", [])
    alternate_calendar_dates = sorted(
        date_value for date_value, source in current.items()
        if source.get("status") == "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE"
    )
    unsupported = value.get("unsupported_source_dates", [])
    unsupported_calendar_dates = sorted(
        date_value for date_value, source in current.items()
        if source.get("status") not in {
            "READY_FOR_FULL_MATERIALIZATION",
            "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE",
        }
    )
    expected_unresolved = [_unresolved_source_record(current[item]) for item in alternate_calendar_dates]
    if (alternate_calendar_dates != ["2026-08-27"] or
            len(unresolved) != value.get("unresolved_source_date_count") or
            [item.get("date") for item in unresolved] != alternate_calendar_dates or
            unresolved != expected_unresolved or
            len(unsupported) != value.get("unsupported_source_date_count") or
            sorted(item.get("date") for item in unsupported) != unsupported_calendar_dates or
            value.get("full_inventory_ready") is not (len(unresolved) == 0 and len(unsupported) == 0) or
            value.get("standard_ready_scope_launchable") is not (len(unsupported) == 0 and [item.get("date") for item in pending] == expected_pending_dates)):
        raise BatchError("CAMPAIGN_UNRESOLVED_SOURCE_DATE_INVENTORY_INVALID")
    for item in unresolved:
        source_row = current.get(item.get("date"), {})
        path = Path(item.get("source_manifest_path", ""))
        actual = _sha256(path) if path.is_file() and not path.is_symlink() else None
        if (source_row.get("status") != item.get("calendar_status") or
                source_row.get("sha256") != item.get("calendar_expected_manifest_sha256") or
                actual != item.get("current_manifest_physical_sha256") or
                item.get("classification") != "BLOCKED_SOURCE_EVIDENCE"):
            raise BatchError("CAMPAIGN_UNRESOLVED_SOURCE_EVIDENCE_CHANGED:" + str(item.get("date")))
    if (transition_root is not None and not allow_transition_successor_preparation and
            value.get("campaign_controller_sha256") != _sha256(Path(__file__).resolve())):
        if transition_manifest is None:
            transition_manifest = _read_manifest(transition_root)
        _validate_runtime_transition(Path(transition_root), value, transition_manifest)
    for binding in value.get("isolated_verified_runs", []):
        root = Path(binding["run_root"])
        if _sha256(Path(binding["ledger_path"])) != binding["ledger_physical_sha256"]:
            raise BatchError("ISOLATED_LEDGER_BINDING_CHANGED:" + binding["date"])
        snapshot = _date_snapshot(root, binding["date"], binding["source_manifest_sha256"])
        if snapshot.get("ledger_canonical_sha256") != binding.get("ledger_canonical_sha256"):
            raise BatchError("ISOLATED_LEDGER_CANONICAL_BINDING_CHANGED:" + binding["date"])
        sources = single._read_ledger(root).get("source_identity", {}).get("sources", {})
        shared = {key: item for key, item in sources.items() if key not in DATE_SPECIFIC_SOURCE_KEYS}
        transition = binding.get("control_only_source_transition")
        expected_transition = _verified_control_only_transition(
            binding["date"], shared, current_shared_sources)
        single_controller_advance = False
        allow_single_controller_advance = (
            allow_unbound_single_date_controller or
            (transition_root is not None and _runtime_transition_sidecar_present(transition_root))
        )
        if allow_single_controller_advance and isinstance(transition, dict):
            prior_current = transition.get("current_shared_source_identity")
            if isinstance(prior_current, dict):
                comparable = json.loads(json.dumps(expected_transition))
                comparable["current_controller_sha256"] = transition.get("current_controller_sha256")
                comparable["current_shared_source_identity"]["controller"] = prior_current.get("controller")
                single_controller_advance = (
                    prior_current.get("controller") == value.get("single_date_controller_sha256") and
                    transition.get("current_controller_sha256") == value.get("single_date_controller_sha256") and
                    current_shared_sources.get("controller") == _sha256(Path(value["single_date_controller_path"]).resolve()) and
                    comparable == transition
                )
        if (shared != binding.get("shared_execution_source_identity") or
                (transition != expected_transition and not single_controller_advance)):
            raise BatchError("ISOLATED_RUN_SHARED_SOURCE_IDENTITY_CHANGED:" + binding["date"])
    return value, current_pending


def _atomic_json(path: Path, value: dict[str, Any], *, write_guard=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".pending." + uuid.uuid4().hex[:12])
    payload = (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8")
    try:
        with pending.open("xb") as stream:
            chunk_bytes = 4 * 1024 * 1024
            for offset in range(0, len(payload), chunk_bytes):
                if write_guard is not None:
                    write_guard(len(payload) - offset)
                stream.write(payload[offset:offset + chunk_bytes])
                stream.flush()
            stream.flush()
            os.fsync(stream.fileno())
        _replace_with_bounded_retry(pending, path)
    except Exception:
        # Preserve a failed pending publication for operator inspection.
        raise


def _replace_with_bounded_retry(source: Path, destination: Path) -> None:
    for attempt in range(5):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))


def _write_manifest(root: Path, manifest: dict[str, Any]) -> None:
    value = dict(manifest)
    value.pop("batch_manifest_sha256", None)
    value["updated_utc"] = _now()
    value["batch_manifest_sha256"] = _canonical_sha(value)
    write_guard = None
    if (value.get("campaign_plan", {}).get("schema") == CAMPAIGN_SCHEMA_ZSTD_V110 and
            isinstance(value.get("volume_budget"), dict)):
        def write_guard(remaining_bytes: int) -> None:
            volume_budget.check(value["volume_budget"], root,
                                operation="BATCH_PROGRESS_MANIFEST_CHUNK",
                                reserve_bytes=remaining_bytes)

    _atomic_json(root / "batch_progress_v100.json", value, write_guard=write_guard)
    manifest.clear()
    manifest.update(value)


def _read_manifest(root: Path) -> dict[str, Any]:
    root = single.ensure_owned_root(root)
    path = root / "batch_progress_v100.json"
    if not path.is_file():
        raise BatchError("BATCH_PROGRESS_MANIFEST_MISSING")
    value = json.loads(path.read_text(encoding="utf-8"))
    supplied = value.pop("batch_manifest_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("BATCH_PROGRESS_MANIFEST_DIGEST_MISMATCH")
    value["batch_manifest_sha256"] = supplied
    if value.get("schema") != SCHEMA or Path(value.get("batch_root", "")).resolve() != root.resolve():
        raise BatchError("BATCH_PROGRESS_IDENTITY_INVALID")
    return value


@contextmanager
def _controller_lock() -> Iterator[None]:
    """Serialize batch controllers on Windows; the lock file is retained."""
    if os.name != "nt":
        raise BatchError("BATCH_CONTROLLER_REQUIRES_WINDOWS_LOCKING")
    import msvcrt

    GLOBAL_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    stream = GLOBAL_LOCK_PATH.open("a+b")
    try:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
            os.fsync(stream.fileno())
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise BatchError("ANOTHER_HISTORICAL_BATCH_CONTROLLER_OWNS_THE_LOCK") from exc
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        stream.close()


def _date_rows(start_date: str, end_date: str) -> tuple[str, list[dict[str, Any]]]:
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError as exc:
        raise BatchError("INVALID_ISO_DATE_RANGE") from exc
    if start.isoformat() != start_date or end.isoformat() != end_date or end < start:
        raise BatchError("INVALID_ISO_DATE_RANGE")
    index_path = single.SOURCE_INDEX.resolve()
    index = json.loads(index_path.read_text(encoding="utf-8"))
    rows = index.get("manifests")
    if not isinstance(rows, list):
        raise BatchError("HISTORICAL_SOURCE_CALENDAR_INVALID")
    seen: set[str] = set()
    selected: list[dict[str, Any]] = []
    for row in rows:
        value = row.get("decision_date") if isinstance(row, dict) else None
        if not isinstance(value, str):
            raise BatchError("HISTORICAL_SOURCE_CALENDAR_DATE_INVALID")
        if value in seen:
            raise BatchError("HISTORICAL_SOURCE_CALENDAR_DUPLICATE_DATE:" + value)
        seen.add(value)
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise BatchError("HISTORICAL_SOURCE_CALENDAR_DATE_INVALID:" + value) from exc
        if parsed.isoformat() != value:
            raise BatchError("HISTORICAL_SOURCE_CALENDAR_DATE_INVALID:" + value)
        if start <= parsed <= end and row.get("status") == "READY_FOR_FULL_MATERIALIZATION":
            manifest_path, payload, physical_hash = single._date_manifest(value)
            selected.append({
                "date": value,
                "calendar_status": row["status"],
                "source_manifest": str(manifest_path.resolve()),
                "source_manifest_sha256": physical_hash,
                "source_payload_identity": _canonical_sha(payload),
                "status": "PENDING",
                "stage_statuses": {str(stage): "PENDING" for stage in range(2, 14)},
                "output_root": None,
                "outputs": [],
                "failure": None,
            })
    selected.sort(key=lambda item: item["date"])
    if not selected:
        raise BatchError("NO_READY_HISTORICAL_DATES_IN_RANGE")
    return _sha256(index_path), selected


def _validate_calendar_binding(manifest: dict[str, Any]) -> None:
    current_index_hash, current_rows = _date_rows(manifest["start_date"], manifest["end_date"])
    if current_index_hash != manifest.get("source_calendar_sha256"):
        raise BatchError("HISTORICAL_SOURCE_CALENDAR_CHANGED_SINCE_BATCH_CREATION")
    expected = [(row["date"], row["source_manifest_sha256"], row["source_payload_identity"]) for row in manifest["dates"]]
    actual = [(row["date"], row["source_manifest_sha256"], row["source_payload_identity"]) for row in current_rows]
    if expected != actual:
        raise BatchError("BATCH_DATE_SOURCE_BINDINGS_CHANGED")


def _date_snapshot(run_root: Path, expected_date: str, expected_manifest_sha: str) -> dict[str, Any]:
    ledger = single._read_ledger(run_root)
    if ledger.get("decision_date") != expected_date or ledger.get("source_manifest_sha256") != expected_manifest_sha:
        raise BatchError("DATE_LEDGER_DOES_NOT_MATCH_BATCH_BINDING:" + expected_date)
    single._verify_completed(ledger)
    stage_statuses = {str(stage): row.get("status", "UNKNOWN") for stage, row in ledger["stages"].items()}
    outputs: dict[str, dict[str, Any]] = {}
    for stage, row in ledger["stages"].items():
        for output in row.get("outputs", []):
            resolved = str(Path(output["path"]).resolve())
            previous = outputs.get(resolved)
            item = {"path": resolved, "bytes": output["bytes"], "sha256": output["sha256"], "stage": int(stage)}
            if previous and previous["sha256"] != item["sha256"]:
                raise BatchError("CONFLICTING_STAGE_OUTPUT_BINDING:" + resolved)
            outputs[resolved] = item
    return {
        "status": ledger.get("status"),
        "stage_statuses": stage_statuses,
        "stage_outputs": [
            {"stage": int(stage), "status": row.get("status", "UNKNOWN"), "outputs": row.get("outputs", []), "error": row.get("error")}
            for stage, row in sorted(ledger["stages"].items(), key=lambda pair: int(pair[0]))
        ],
        "output_root": str(run_root.resolve()),
        "outputs": sorted(outputs.values(), key=lambda item: item["path"]),
        "output_reference_count": sum(len(row.get("outputs", [])) for row in ledger["stages"].values()),
        "output_bytes_by_stage_reference": sum(item["bytes"] for row in ledger["stages"].values() for item in row.get("outputs", [])),
        "ledger_sha256": _sha256(run_root / "workflow_ledger_v100.json"),
        "ledger_canonical_sha256": ledger.get("ledger_sha256"),
        "failure": ledger.get("error"),
    }


def _refresh_completed(root: Path, manifest: dict[str, Any], row: dict[str, Any]) -> bool:
    run_root = root / f"run_{row['date']}"
    if not run_root.exists():
        if row.get("status") == "COMPLETE_VERIFIED":
            raise BatchError("COMPLETED_BATCH_DATE_OUTPUT_ROOT_MISSING:" + row["date"])
        return False
    if not (run_root / "workflow_ledger_v100.json").is_file():
        raise BatchError("DATE_OUTPUT_ROOT_HAS_NO_VALID_LEDGER:" + row["date"])
    snapshot = _date_snapshot(run_root, row["date"], row["source_manifest_sha256"])
    row.update(snapshot)
    if snapshot["status"] == "COMPLETE_VERIFIED":
        row["status"] = "COMPLETE_VERIFIED"
        row["failure"] = None
        return True
    row["status"] = "INTERRUPTED" if snapshot["status"] in {"RUNNING", "PENDING", "INTERRUPTED"} else snapshot["status"]
    return False


def _campaign_storage_metrics(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    rows = manifest["dates"]
    completed = [row for row in rows if row.get("status") == "COMPLETE_VERIFIED"]
    logical_used = sum(
        row.get("actual_storage_bytes_on_disk") or _directory_bytes(Path(row["output_root"]))
        for row in completed if row.get("output_root")
    )
    completed_used = sum(
        row.get("actual_allocated_bytes_on_disk") or row.get("actual_storage_bytes_on_disk") or
        _directory_bytes(Path(row["output_root"]))
        for row in completed if row.get("output_root")
    )
    # Report the whole owned batch root, including partial dates and control
    # evidence; this measurement is informational and never a campaign cap.
    used = _directory_bytes(root) if root.exists() else completed_used
    observed = max((row.get("actual_storage_bytes_on_disk", 0) for row in completed), default=0)
    budget = max(manifest.get("conservative_per_date_budget_bytes", 0), observed * 2)
    retained_budget = int(manifest.get("conservative_retained_per_date_budget_bytes", budget))
    remaining = sum(row.get("status") != "COMPLETE_VERIFIED" for row in rows)
    free = shutil.disk_usage(root if root.exists() else root.parent).free
    budget_state = manifest.get("volume_budget") or {}
    baseline_free = budget_state.get("baseline_free_bytes")
    current_growth = max(0, int(baseline_free) - free) if isinstance(baseline_free, int) else None
    peak_growth = max(int(budget_state.get("peak_free_space_loss_bytes", 0)), current_growth or 0)
    observed_ratio = (used / logical_used) if logical_used else None
    projected_remaining_at_observed_ratio = int(remaining * budget * observed_ratio) if observed_ratio is not None else None
    return {
        "source_dates_total": manifest.get("source_date_count", len(rows)),
        "previously_accepted_dates": manifest.get("accepted_prefix_date_count", 0),
        "previously_verified_isolated_dates": manifest.get("isolated_verified_date_count", 0),
        "pre_start_ready_dates_out_of_scope": manifest.get("pre_start_ready_date_count", 0),
        "planned_campaign_dates": len(rows),
        "newly_completed_dates": len(completed),
        "remaining_campaign_dates": remaining,
        "failed_or_blocked_dates": sum(row.get("status") in {"FAILED", "BLOCKED"} for row in rows),
        "blocked_source_dates": manifest.get("blocked_source_date_count", 0),
        "overall_source_calendar_complete": bool(manifest.get("overall_source_calendar_complete", True)),
        "campaign_execution_complete": remaining == 0 and not any(row.get("status") in {"FAILED", "BLOCKED"} for row in rows),
        "storage_paused_dates": int(manifest.get("status") == "STORAGE_PAUSED"),
        "actual_storage_bytes_used": used,
        "actual_logical_storage_bytes_used": logical_used,
        "measured_compression_savings_bytes": max(0, logical_used - completed_used),
        "measured_compression_ratio": (used / logical_used) if logical_used else 1.0,
        "observed_completed_allocated_to_logical_ratio": observed_ratio,
        "projected_remaining_bytes_at_observed_completed_ratio": projected_remaining_at_observed_ratio,
        "projection_is_provisional": True,
        "conservative_per_date_budget_bytes": budget,
        "conservative_retained_per_date_budget_bytes": retained_budget,
        "conservative_remaining_storage_estimate_bytes": remaining * budget,
        "free_bytes": free,
        "volume_baseline_free_bytes": baseline_free,
        "volume_current_growth_bytes": current_growth,
        "volume_peak_free_space_loss_bytes": peak_growth,
        "volume_minimum_free_bytes": budget_state.get("minimum_free_bytes"),
        "projected_free_after_next_date_reservation_bytes": free - budget if remaining else free,
        "minimum_free_floor_satisfied_now": free >= volume_budget.DEFAULT_MINIMUM_FREE_BYTES,
        "volume_baseline_delta_is_reporting_only": True,
        "volume_budget_strict_os_quota": budget_state.get("strict_os_quota"),
        "volume_budget_enforcement_limitation": budget_state.get("enforcement_limitation"),
        "next_date": next((row["date"] for row in rows if row.get("status") != "COMPLETE_VERIFIED"), None),
    }


def _transition_prefix_projection(manifest: dict[str, Any], activation_date: str) -> list[dict[str, Any]]:
    projection = []
    for row in manifest.get("dates", []):
        if row.get("date") >= activation_date:
            break
        if row.get("status") != "COMPLETE_VERIFIED":
            raise BatchError("RUNTIME_TRANSITION_PRIOR_DATE_NOT_COMPLETE:" + str(row.get("date")))
        projection.append({key: row.get(key) for key in (
            "date", "source_manifest_sha256", "source_payload_identity", "outputs",
            "stage_outputs", "storage_retention", "actual_storage_bytes_on_disk",
            "actual_allocated_bytes_on_disk",
        )})
    return projection


def _transition_prefix_evidence(root: Path, manifest: dict[str, Any], activation_date: str) -> list[dict[str, Any]]:
    """Return immutable date/output/archive identities for a new runtime boundary.

    Storage measurements and retention summary timestamps are operational reports,
    so they are deliberately excluded. Ledger, output, and archive identities are
    reverified from their physical evidence before they enter this projection.
    """
    from tools.workflow.historical_replay import historical_storage_retention_v100 as retention

    evidence: list[dict[str, Any]] = []
    for row in manifest.get("dates", []):
        if row.get("date") >= activation_date:
            break
        if row.get("status") != "COMPLETE_VERIFIED":
            raise BatchError("RUNTIME_TRANSITION_PRIOR_DATE_NOT_COMPLETE:" + str(row.get("date")))
        run_root = root / f"run_{row['date']}"
        snapshot = _date_snapshot(run_root, row["date"], row["source_manifest_sha256"])
        if (snapshot.get("status") != "COMPLETE_VERIFIED" or
                snapshot.get("outputs") != row.get("outputs") or
                snapshot.get("stage_outputs") != row.get("stage_outputs")):
            raise BatchError("RUNTIME_TRANSITION_PREFIX_LEDGER_MISMATCH:" + row["date"])
        archived = retention.verify_zstd_retention(
            run_root, row["date"], row["source_manifest_sha256"]
        )
        receipt_path = run_root / retention.ZSTD_RECEIPT_NAME
        receipt_sha = _sha256(receipt_path)
        retained = row.get("storage_retention") or {}
        if (archived.get("status") != "COMPLETE_VERIFIED" or
                retained.get("status") != "COMPLETE_VERIFIED" or
                retained.get("journal_sha256") != receipt_sha or
                retained.get("raw_removal_performed") is not True):
            raise BatchError("RUNTIME_TRANSITION_PREFIX_ARCHIVE_MISMATCH:" + row["date"])
        evidence.append({
            "date": row["date"],
            "source_manifest_sha256": row["source_manifest_sha256"],
            "source_payload_identity": row["source_payload_identity"],
            "ledger_physical_sha256": snapshot["ledger_sha256"],
            "ledger_canonical_sha256": snapshot["ledger_canonical_sha256"],
            "outputs_canonical_sha256": _canonical_sha(snapshot["outputs"]),
            "stage_outputs_canonical_sha256": _canonical_sha(snapshot["stage_outputs"]),
            "retention_receipt_path": str(receipt_path.resolve()),
            "retention_receipt_sha256": receipt_sha,
            "archived_output_count": len(archived.get("files", [])),
            "raw_removal_verified": True,
        })
    return evidence


def _verify_reusable_transition_prefix(root: Path, manifest: dict[str, Any], activation_date: str,
                                       evidence: list[dict[str, Any]]) -> None:
    """Revalidate accepted prefix identities without repeating archive decompression.

    A prior transition already verified decoded archive hashes. This check proves
    the current progress rows, ledgers, receipts, and stored archive bytes still
    match that exact evidence before a control-only transition reuses it.
    """
    from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
    rows = [row for row in manifest.get("dates", []) if row.get("date", "") < activation_date]
    if len(rows) != len(evidence) or any(row.get("status") != "COMPLETE_VERIFIED" for row in rows):
        raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_SCOPE_INVALID")
    for row, identity in zip(rows, evidence):
        date_value = row["date"]
        if (identity.get("date") != date_value or
                identity.get("source_manifest_sha256") != row.get("source_manifest_sha256") or
                identity.get("source_payload_identity") != row.get("source_payload_identity")):
            raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_DATE_BINDING_CHANGED:" + date_value)
        manifest_path, payload, manifest_hash = single._date_manifest(date_value)
        if (manifest_hash != row.get("source_manifest_sha256") or
                _canonical_sha(payload) != row.get("source_payload_identity")):
            raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_SOURCE_MANIFEST_CHANGED:" + date_value)
        run_root = root / f"run_{date_value}"
        ledger_path = run_root / "workflow_ledger_v100.json"
        if ledger_path.is_symlink() or not ledger_path.is_file() or _sha256(ledger_path) != identity.get("ledger_physical_sha256"):
            raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_LEDGER_PHYSICAL_CHANGED:" + date_value)
        ledger = single._read_ledger(run_root)
        if (ledger.get("status") != "COMPLETE_VERIFIED" or
                ledger.get("decision_date") != date_value or
                ledger.get("source_manifest_sha256") != row.get("source_manifest_sha256") or
                ledger.get("ledger_sha256") != identity.get("ledger_canonical_sha256")):
            raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_LEDGER_BINDING_CHANGED:" + date_value)
        outputs: dict[str, dict[str, Any]] = {}
        for stage, stage_row in ledger.get("stages", {}).items():
            for output in stage_row.get("outputs", []):
                resolved = str(Path(output["path"]).resolve())
                item = {"path": resolved, "bytes": output["bytes"],
                        "sha256": output["sha256"], "stage": int(stage)}
                previous = outputs.get(resolved)
                if previous and previous["sha256"] != item["sha256"]:
                    raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_OUTPUT_CONFLICT:" + date_value)
                outputs[resolved] = item
        stage_outputs = [
            {"stage": int(stage), "status": stage_row.get("status", "UNKNOWN"),
             "outputs": stage_row.get("outputs", []), "error": stage_row.get("error")}
            for stage, stage_row in sorted(ledger.get("stages", {}).items(), key=lambda pair: int(pair[0]))
        ]
        output_rows = sorted(outputs.values(), key=lambda item: item["path"])
        if (output_rows != row.get("outputs") or stage_outputs != row.get("stage_outputs") or
                _canonical_sha(output_rows) != identity.get("outputs_canonical_sha256") or
                _canonical_sha(stage_outputs) != identity.get("stage_outputs_canonical_sha256")):
            raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_OUTPUT_BINDING_CHANGED:" + date_value)
        receipt_path = run_root / retention.ZSTD_RECEIPT_NAME
        if (str(receipt_path.resolve()) != identity.get("retention_receipt_path") or
                receipt_path.is_symlink() or not receipt_path.is_file() or
                _sha256(receipt_path) != identity.get("retention_receipt_sha256")):
            raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_RECEIPT_CHANGED:" + date_value)
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt_digest = receipt.pop("canonical_sha256", None)
        if (receipt_digest != _canonical_sha(receipt) or receipt.get("status") != "COMPLETE_VERIFIED" or
                receipt.get("decision_date") != date_value or
                receipt.get("source_manifest_sha256") != row.get("source_manifest_sha256") or
                receipt.get("ledger_physical_sha256") != identity.get("ledger_physical_sha256") or
                receipt.get("ledger_canonical_sha256") != identity.get("ledger_canonical_sha256") or
                receipt.get("raw_removal_performed") is not True or
                len(receipt.get("files", [])) != identity.get("archived_output_count")):
            raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_RECEIPT_BINDING_CHANGED:" + date_value)
        for archived in receipt["files"]:
            archive_path = (run_root / archived["archive_relative_path"]).resolve()
            try:
                archive_path.relative_to(run_root.resolve())
            except ValueError as exc:
                raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_ARCHIVE_ESCAPES_RUN:" + date_value) from exc
            if (archive_path.is_symlink() or not archive_path.is_file() or
                    archive_path.stat().st_size != archived.get("stored_bytes") or
                    _sha256(archive_path) != archived.get("stored_sha256")):
                raise BatchError("RUNTIME_TRANSITION_REUSED_PREFIX_ARCHIVE_PHYSICAL_CHANGED:" + date_value)


def _read_transition_v101(root: Path) -> dict[str, Any]:
    path = root / RUNTIME_TRANSITION_V101_FILENAME
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_MISSING_OR_LINKED")
    value = json.loads(path.read_text(encoding="utf-8"))
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _validate_runtime_transition_v101(root: Path, plan: dict[str, Any],
                                      manifest: dict[str, Any]) -> dict[str, Any]:
    transition = _read_transition_v101(root)
    parent = _read_runtime_transition(root)
    parent_path = root / RUNTIME_TRANSITION_FILENAME
    controller_path = Path(__file__).resolve()
    current_sha = _sha256(controller_path)
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    if (transition.get("schema") != RUNTIME_TRANSITION_V101_SCHEMA or
            parent.get("schema") != RUNTIME_TRANSITION_SCHEMA or
            parent.get("campaign_id") != plan.get("campaign_id") or
            Path(parent.get("batch_root", "")).resolve() != root.resolve() or
            Path(parent.get("campaign_plan_path", "")).resolve() != plan_path or
            parent.get("campaign_plan_physical_sha256") != _sha256(plan_path) or
            parent.get("campaign_plan_canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
            parent.get("source_calendar_sha256") != plan.get("source_calendar_sha256") or
            parent.get("predecessor_controller_sha256") != plan.get("campaign_controller_sha256") or
            transition.get("campaign_id") != plan.get("campaign_id") or
            Path(transition.get("batch_root", "")).resolve() != root.resolve() or
            transition.get("campaign_plan_path") != str(plan_path) or
            transition.get("campaign_plan_physical_sha256") != _sha256(plan_path) or
            transition.get("campaign_plan_canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
            transition.get("parent_transition_physical_sha256") != _sha256(parent_path) or
            transition.get("parent_transition_canonical_sha256") != parent.get("canonical_sha256") or
            transition.get("parent_successor_controller_sha256") != parent.get("successor_controller_sha256") or
            parent.get("successor_controller_sha256") != PREVIOUS_TRANSITION_CONTROLLER_SHA256 or
            transition.get("successor_controller_path") != str(controller_path) or
            transition.get("successor_controller_sha256") != current_sha or
            transition.get("source_calendar_sha256") != plan.get("source_calendar_sha256")):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_BINDING_INVALID")
    inventory = plan.get("storage_runtime_source_inventory")
    successor_inventory = transition.get("successor_storage_runtime_source_inventory")
    parent_inventory = parent.get("successor_storage_runtime_source_inventory")
    if (not isinstance(inventory, dict) or not isinstance(successor_inventory, dict) or
            not isinstance(parent_inventory, dict) or set(inventory) != set(successor_inventory) or
            set(inventory) != set(parent_inventory)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_INVENTORY_INVALID")
    for relative, record in inventory.items():
        expected_path = Path(record.get("path", "")).resolve()
        if (Path(successor_inventory.get(relative, {}).get("path", "")).resolve() != expected_path or
                Path(parent_inventory.get(relative, {}).get("path", "")).resolve() != expected_path):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_INVENTORY_PATH_CHANGED:" + relative)
        if relative == BATCH_CONTROLLER_REL:
            if (record.get("sha256") != plan.get("campaign_controller_sha256") or
                    parent_inventory[relative].get("sha256") != transition.get("parent_successor_controller_sha256") or
                    successor_inventory[relative].get("sha256") != current_sha):
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_CONTROLLER_HASH_INVALID")
        elif (parent_inventory.get(relative) != record or successor_inventory.get(relative) != record or
              not expected_path.is_file() or _sha256(expected_path) != record.get("sha256")):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_UNRELATED_SOURCE_CHANGED:" + relative)
    activation = transition.get("activation_date")
    ordered_dates = [row.get("date") for row in manifest.get("dates", [])]
    if (activation not in ordered_dates or
            ordered_dates != [row.get("date") for row in plan.get("campaign_dates", [])] or
            transition.get("activation_date_index") != ordered_dates.index(activation) or
            activation != next((row.get("date") for row in manifest.get("dates", [])
                                if row.get("status") != "COMPLETE_VERIFIED"), None)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_DATE_SCOPE_INVALID")
    prefix = _transition_prefix_evidence(root, manifest, activation)
    if (transition.get("completed_prefix_count") != len(prefix) or
            transition.get("completed_prefix_last_date") != (prefix[-1]["date"] if prefix else None) or
            transition.get("completed_prefix_evidence") != prefix or
            transition.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(prefix)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V101_COMPLETED_PREFIX_CHANGED")
    return transition


def _read_transition_v102(root: Path) -> dict[str, Any]:
    path = root / RUNTIME_TRANSITION_V102_FILENAME
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_MISSING_OR_LINKED")
    value = json.loads(path.read_text(encoding="utf-8"))
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _validate_runtime_transition_v102(root: Path, plan: dict[str, Any],
                                      manifest: dict[str, Any], *,
                                      verified_prefix_evidence: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    transition = _read_transition_v102(root)
    parent = _read_transition_v101(root)
    parent_path = root / RUNTIME_TRANSITION_V101_FILENAME
    grandparent_path = root / RUNTIME_TRANSITION_FILENAME
    grandparent = _read_runtime_transition(root)
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    controller_path = Path(__file__).resolve()
    writer_path = Path(plan.get("storage_runtime_source_inventory", {}).get(GUARDED_WRITER_REL, {}).get("path", "")).resolve()
    current_controller_sha = _sha256(controller_path)
    current_writer_sha = _sha256(writer_path)
    binding_checks = (
        ("schema", transition.get("schema") == RUNTIME_TRANSITION_V102_SCHEMA),
        ("parent_schema", parent.get("schema") == RUNTIME_TRANSITION_V101_SCHEMA),
        ("parent_campaign", parent.get("campaign_id") == plan.get("campaign_id")),
        ("parent_root", Path(parent.get("batch_root", "")).resolve() == root.resolve()),
        ("parent_plan_path", Path(parent.get("campaign_plan_path", "")).resolve() == plan_path),
        ("parent_plan_physical", parent.get("campaign_plan_physical_sha256") == _sha256(plan_path)),
        ("parent_plan_canonical", parent.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256")),
        ("parent_transition_physical", parent.get("parent_transition_physical_sha256") == _sha256(grandparent_path)),
        ("parent_transition_canonical", parent.get("parent_transition_canonical_sha256") == grandparent.get("canonical_sha256")),
        ("grandparent_campaign", grandparent.get("campaign_id") == plan.get("campaign_id")),
        ("grandparent_controller", grandparent.get("predecessor_controller_sha256") == plan.get("campaign_controller_sha256")),
        ("parent_runtime_controller", parent.get("parent_successor_controller_sha256") == PREVIOUS_TRANSITION_CONTROLLER_SHA256),
        ("parent_successor_controller", parent.get("successor_controller_sha256") == PREVIOUS_TRANSITION_V101_CONTROLLER_SHA256),
        ("campaign", transition.get("campaign_id") == plan.get("campaign_id")),
        ("root", Path(transition.get("batch_root", "")).resolve() == root.resolve()),
        ("plan_path", Path(transition.get("campaign_plan_path", "")).resolve() == plan_path),
        ("plan_physical", transition.get("campaign_plan_physical_sha256") == _sha256(plan_path)),
        ("plan_canonical", transition.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256")),
        ("transition_parent_physical", transition.get("parent_transition_physical_sha256") == _sha256(parent_path)),
        ("transition_parent_canonical", transition.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256")),
        ("parent_controller", transition.get("parent_controller_sha256") == parent.get("successor_controller_sha256")),
        ("parent_writer", transition.get("parent_guarded_writer_sha256") == parent.get("successor_storage_runtime_source_inventory", {}).get(GUARDED_WRITER_REL, {}).get("sha256")),
        ("successor_controller_path", transition.get("successor_controller_path") == str(controller_path)),
        ("successor_controller_sha", transition.get("successor_controller_sha256") == current_controller_sha),
        ("successor_writer_path", transition.get("successor_guarded_writer_path") == str(writer_path)),
        ("successor_writer_sha", transition.get("successor_guarded_writer_sha256") == current_writer_sha),
        ("source_calendar", transition.get("source_calendar_sha256") == plan.get("source_calendar_sha256")),
    )
    failed_binding = next((name for name, passed in binding_checks if not passed), None)
    if failed_binding is not None:
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_BINDING_INVALID:" + failed_binding)
    plan_inventory = plan.get("storage_runtime_source_inventory")
    previous_inventory = parent.get("successor_storage_runtime_source_inventory")
    successor_inventory = transition.get("successor_storage_runtime_source_inventory")
    if (not isinstance(plan_inventory, dict) or not isinstance(previous_inventory, dict) or
            not isinstance(successor_inventory, dict) or set(plan_inventory) != set(previous_inventory) or
            set(plan_inventory) != set(successor_inventory)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_INVENTORY_INVALID")
    for relative, record in plan_inventory.items():
        path = Path(record.get("path", "")).resolve()
        previous = previous_inventory.get(relative, {})
        successor = successor_inventory.get(relative, {})
        if Path(previous.get("path", "")).resolve() != path or Path(successor.get("path", "")).resolve() != path:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_INVENTORY_PATH_CHANGED:" + relative)
        if relative == BATCH_CONTROLLER_REL:
            if (record.get("sha256") != plan.get("campaign_controller_sha256") or
                    previous.get("sha256") != transition.get("parent_controller_sha256") or
                    successor.get("sha256") != current_controller_sha):
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_CONTROLLER_IDENTITY_INVALID")
        elif relative == GUARDED_WRITER_REL:
            if (record.get("sha256") != previous.get("sha256") or
                    successor.get("sha256") != current_writer_sha):
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_WRITER_IDENTITY_INVALID")
        elif (previous != record or successor != record or not path.is_file() or
              _sha256(path) != record.get("sha256")):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_UNRELATED_SOURCE_CHANGED:" + relative)
    activation = transition.get("activation_date")
    ordered = [row.get("date") for row in manifest.get("dates", [])]
    if (ordered != [row.get("date") for row in plan.get("campaign_dates", [])] or
            activation not in ordered or transition.get("activation_date_index") != ordered.index(activation) or
            activation != next((row.get("date") for row in manifest.get("dates", [])
                                if row.get("status") != "COMPLETE_VERIFIED"), None)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_DATE_SCOPE_INVALID")
    evidence = (verified_prefix_evidence if verified_prefix_evidence is not None else
                _transition_prefix_evidence(root, manifest, activation))
    parent_evidence = parent.get("completed_prefix_evidence", [])
    if (transition.get("completed_prefix_count") != len(evidence) or
            transition.get("completed_prefix_last_date") != (evidence[-1]["date"] if evidence else None) or
            transition.get("completed_prefix_evidence") != evidence or
            transition.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(evidence) or
            evidence[:len(parent_evidence)] != parent_evidence or
            parent.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(parent_evidence)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V102_COMPLETED_PREFIX_CHANGED")
    return transition


def _read_transition_v103(root: Path) -> dict[str, Any]:
    path = root / RUNTIME_TRANSITION_V103_FILENAME
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_MISSING_OR_LINKED")
    value = json.loads(path.read_text(encoding="utf-8"))
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _verify_superseded_transition_v103(root: Path, transition: dict[str, Any],
                                      plan: dict[str, Any]) -> None:
    """Verify retained bytes for a stale, never-accepted v103 preparation candidate."""
    retained = transition.get("superseded_candidate_evidence")
    if retained is None:
        return
    if not isinstance(retained, list) or not retained:
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_EVIDENCE_INVALID")
    expected_bindings = (
        ("schema", RUNTIME_TRANSITION_V103_SCHEMA),
        ("campaign_id", plan.get("campaign_id")),
        ("batch_root", str(root.resolve())),
        ("campaign_plan_path", transition.get("campaign_plan_path")),
        ("campaign_plan_physical_sha256", transition.get("campaign_plan_physical_sha256")),
        ("campaign_plan_canonical_sha256", transition.get("campaign_plan_canonical_sha256")),
        ("source_calendar_sha256", transition.get("source_calendar_sha256")),
        ("parent_transition_path", transition.get("parent_transition_path")),
        ("parent_transition_physical_sha256", transition.get("parent_transition_physical_sha256")),
        ("parent_transition_canonical_sha256", transition.get("parent_transition_canonical_sha256")),
        ("activation_date", transition.get("activation_date")),
        ("activation_date_index", transition.get("activation_date_index")),
        ("completed_prefix_count", transition.get("completed_prefix_count")),
        ("completed_prefix_last_date", transition.get("completed_prefix_last_date")),
        ("completed_prefix_evidence", transition.get("completed_prefix_evidence")),
        ("completed_prefix_evidence_canonical_sha256", transition.get("completed_prefix_evidence_canonical_sha256")),
    )
    seen: set[str] = set()
    for item in retained:
        if not isinstance(item, dict):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_EVIDENCE_INVALID")
        name = item.get("filename")
        physical = item.get("physical_sha256")
        canonical = item.get("canonical_sha256")
        if (not isinstance(name, str) or not re.fullmatch(r"batch_runtime_transition_v103_superseded_[0-9a-f]{16}\.json", name) or
                not isinstance(physical, str) or not re.fullmatch(r"[0-9a-f]{64}", physical) or
                not isinstance(canonical, str) or not re.fullmatch(r"[0-9a-f]{64}", canonical) or
                name != f"batch_runtime_transition_v103_superseded_{physical[:16]}.json" or name in seen):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_EVIDENCE_INVALID")
        seen.add(name)
        path = root / name
        if path.is_symlink() or not path.is_file() or _sha256(path) != physical:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_PHYSICAL_CHANGED")
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_RECORD_INVALID") from exc
        supplied = previous.pop("canonical_sha256", None)
        if supplied != canonical or supplied != _canonical_sha(previous):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_DIGEST_MISMATCH")
        if any(previous.get(key) != expected for key, expected in expected_bindings):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_BINDING_CHANGED")


def _validate_runtime_transition_v103(root: Path, plan: dict[str, Any], manifest: dict[str, Any], *,
                                      verified_prefix_evidence: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    transition = _read_transition_v103(root)
    parent_path = root / RUNTIME_TRANSITION_V102_FILENAME
    parent = _read_transition_v102(root)
    parent_v101_path = root / RUNTIME_TRANSITION_V101_FILENAME
    parent_v101 = _read_transition_v101(root)
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    controller_path = Path(__file__).resolve()
    single_controller_path = Path(single.__file__).resolve()
    writer_path = Path(plan.get("storage_runtime_source_inventory", {}).get(GUARDED_WRITER_REL, {}).get("path", "")).resolve()
    current_hashes = {
        BATCH_CONTROLLER_REL: _sha256(controller_path),
        SINGLE_DATE_CONTROLLER_REL: _sha256(single_controller_path),
        GUARDED_WRITER_REL: _sha256(writer_path),
    }
    checks = (
        ("schema", transition.get("schema") == RUNTIME_TRANSITION_V103_SCHEMA),
        ("campaign", transition.get("campaign_id") == plan.get("campaign_id")),
        ("root", Path(transition.get("batch_root", "")).resolve() == root.resolve()),
        ("plan_path", Path(transition.get("campaign_plan_path", "")).resolve() == plan_path),
        ("plan_physical", transition.get("campaign_plan_physical_sha256") == _sha256(plan_path)),
        ("plan_canonical", transition.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256")),
        ("source_calendar", transition.get("source_calendar_sha256") == plan.get("source_calendar_sha256")),
        ("parent_path", Path(transition.get("parent_transition_path", "")).resolve() == parent_path.resolve()),
        ("parent_physical", transition.get("parent_transition_physical_sha256") == _sha256(parent_path)),
        ("parent_canonical", transition.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256")),
        ("parent_v101_physical", parent.get("parent_transition_physical_sha256") == _sha256(parent_v101_path)),
        ("parent_v101_canonical", parent.get("parent_transition_canonical_sha256") == parent_v101.get("canonical_sha256")),
        ("parent_controller", transition.get("parent_controller_sha256") == parent.get("successor_controller_sha256")),
        ("parent_writer", transition.get("parent_guarded_writer_sha256") == parent.get("successor_guarded_writer_sha256")),
        ("parent_single_controller", transition.get("parent_single_date_controller_sha256") == plan.get("single_date_controller_sha256")),
        ("plan_single_controller_path", Path(plan.get("single_date_controller_path", "")).resolve() == single_controller_path),
        ("controller_path", transition.get("successor_controller_path") == str(controller_path)),
        ("single_controller_path", transition.get("successor_single_date_controller_path") == str(single_controller_path)),
        ("writer_path", transition.get("successor_guarded_writer_path") == str(writer_path)),
    )
    failed = next((name for name, passed in checks if not passed), None)
    if failed:
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_BINDING_INVALID:" + failed)
    _verify_superseded_transition_v103(root, transition, plan)
    inventory = transition.get("successor_storage_runtime_source_inventory")
    plan_inventory = plan.get("storage_runtime_source_inventory")
    parent_inventory = parent.get("successor_storage_runtime_source_inventory")
    expected_keys = set(plan_inventory or {}) | {SINGLE_DATE_CONTROLLER_REL}
    if (not isinstance(inventory, dict) or set(inventory) != expected_keys or
            not isinstance(parent_inventory, dict) or set(parent_inventory) != set(plan_inventory or {})):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_INVENTORY_INVALID")
    for relative, record in plan_inventory.items():
        previous = parent_inventory.get(relative, {})
        successor = inventory.get(relative, {})
        expected_path = Path(record.get("path", "")).resolve()
        if (Path(previous.get("path", "")).resolve() != expected_path or
                Path(successor.get("path", "")).resolve() != expected_path):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_INVENTORY_PATH_CHANGED:" + relative)
        if relative == BATCH_CONTROLLER_REL:
            valid = (transition.get("parent_controller_sha256") == previous.get("sha256") and
                     successor.get("sha256") == current_hashes[relative])
        elif relative == GUARDED_WRITER_REL:
            valid = (record.get("sha256") == parent.get("parent_guarded_writer_sha256") and
                     transition.get("parent_guarded_writer_sha256") == previous.get("sha256") and
                     previous.get("sha256") == successor.get("sha256") == current_hashes[relative])
        else:
            valid = previous == record and successor == record and _sha256(expected_path) == record.get("sha256")
        if not valid:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SOURCE_IDENTITY_INVALID:" + relative)
    single_record = inventory[SINGLE_DATE_CONTROLLER_REL]
    if (Path(single_record.get("path", "")).resolve() != single_controller_path or
            single_record.get("sha256") != current_hashes[SINGLE_DATE_CONTROLLER_REL] or
            transition.get("successor_controller_sha256") != current_hashes[BATCH_CONTROLLER_REL] or
            transition.get("successor_single_date_controller_sha256") != current_hashes[SINGLE_DATE_CONTROLLER_REL] or
            transition.get("successor_guarded_writer_sha256") != current_hashes[GUARDED_WRITER_REL]):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUCCESSOR_IDENTITY_INVALID")
    activation = transition.get("activation_date")
    ordered = [row.get("date") for row in manifest.get("dates", [])]
    plan_ordered = [row.get("date") for row in plan.get("campaign_dates", [])]
    if (ordered != plan_ordered or activation not in ordered or
            transition.get("activation_date_index") != ordered.index(activation) or
            activation != next((row.get("date") for row in manifest.get("dates", [])
                                if row.get("status") != "COMPLETE_VERIFIED"), None)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_DATE_SCOPE_INVALID")
    evidence = (verified_prefix_evidence if verified_prefix_evidence is not None else
                _transition_prefix_evidence(root, manifest, activation))
    parent_evidence = parent.get("completed_prefix_evidence", [])
    if (transition.get("completed_prefix_count") != len(evidence) or
            transition.get("completed_prefix_last_date") != (evidence[-1]["date"] if evidence else None) or
            transition.get("completed_prefix_evidence") != evidence or
            transition.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(evidence) or
            evidence[:len(parent_evidence)] != parent_evidence or
            parent.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(parent_evidence)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_COMPLETED_PREFIX_CHANGED")
    return transition


def _read_transition_v104(root: Path) -> dict[str, Any]:
    path = root / RUNTIME_TRANSITION_V104_FILENAME
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_MISSING_OR_LINKED")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_RECORD_INVALID") from exc
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _validate_v103_parent_for_v104(root: Path, plan: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    """Verify the accepted predecessor transition without requiring it to bind today's code."""
    parent_path = root / RUNTIME_TRANSITION_V103_FILENAME
    parent = _read_transition_v103(root)
    path102 = root / RUNTIME_TRANSITION_V102_FILENAME
    parent102 = _read_transition_v102(root)
    path101 = root / RUNTIME_TRANSITION_V101_FILENAME
    parent101 = _read_transition_v101(root)
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    checks = (
        parent.get("schema") == RUNTIME_TRANSITION_V103_SCHEMA,
        parent.get("campaign_id") == plan.get("campaign_id"),
        Path(parent.get("batch_root", "")).resolve() == root.resolve(),
        Path(parent.get("campaign_plan_path", "")).resolve() == plan_path,
        parent.get("campaign_plan_physical_sha256") == _sha256(plan_path),
        parent.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"),
        parent.get("source_calendar_sha256") == plan.get("source_calendar_sha256"),
        Path(parent.get("parent_transition_path", "")).resolve() == path102.resolve(),
        parent.get("parent_transition_physical_sha256") == _sha256(path102),
        parent.get("parent_transition_canonical_sha256") == parent102.get("canonical_sha256"),
        parent102.get("parent_transition_physical_sha256") == _sha256(path101),
        parent102.get("parent_transition_canonical_sha256") == parent101.get("canonical_sha256"),
        parent.get("parent_controller_sha256") == parent102.get("successor_controller_sha256"),
        parent.get("parent_guarded_writer_sha256") == parent102.get("successor_guarded_writer_sha256"),
        parent.get("parent_single_date_controller_sha256") == plan.get("single_date_controller_sha256"),
    )
    if not all(checks):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_BINDING_INVALID")
    _verify_superseded_transition_v103(root, parent, plan)
    evidence = parent.get("completed_prefix_evidence")
    if (not isinstance(evidence, list) or
            parent.get("completed_prefix_count") != len(evidence) or
            parent.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(evidence)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_PREFIX_INVALID")
    activation = parent.get("activation_date")
    ordered = [row.get("date") for row in manifest.get("dates", [])]
    if (activation not in ordered or parent.get("activation_date_index") != ordered.index(activation) or
            len(evidence) != ordered.index(activation)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_SCOPE_INVALID")
    _verify_reusable_transition_prefix(root, manifest, activation, evidence)
    inventory = parent.get("successor_storage_runtime_source_inventory")
    base = plan.get("storage_runtime_source_inventory")
    if not isinstance(inventory, dict) or set(inventory) != set(base or {}) | {SINGLE_DATE_CONTROLLER_REL}:
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_INVENTORY_INVALID")
    for relative, record in (base or {}).items():
        item = inventory.get(relative, {})
        if Path(item.get("path", "")).resolve() != Path(record.get("path", "")).resolve():
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_SOURCE_PATH_INVALID:" + relative)
        if relative == BATCH_CONTROLLER_REL:
            if item.get("sha256") != parent.get("successor_controller_sha256"):
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_CONTROLLER_INVALID")
        elif relative == GUARDED_WRITER_REL:
            if (item.get("sha256") != parent.get("successor_guarded_writer_sha256") or
                    parent.get("successor_guarded_writer_sha256") != parent.get("parent_guarded_writer_sha256")):
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_WRITER_INVALID")
        elif item != record or _sha256(Path(record.get("path", ""))) != record.get("sha256"):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_SOURCE_INVALID:" + relative)
    single_record = inventory.get(SINGLE_DATE_CONTROLLER_REL, {})
    single_path = Path(single.__file__).resolve()
    if (Path(single_record.get("path", "")).resolve() != single_path or
            single_record.get("sha256") != parent.get("successor_single_date_controller_sha256") or
            _sha256(single_path) != parent.get("successor_single_date_controller_sha256")):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PREDECESSOR_SINGLE_CONTROLLER_INVALID")
    return parent


def _validate_runtime_transition_v104(root: Path, plan: dict[str, Any], manifest: dict[str, Any], *,
                                      allow_successor_controller_mismatch: bool = False) -> dict[str, Any]:
    transition = _read_transition_v104(root)
    parent = _validate_v103_parent_for_v104(root, plan, manifest)
    target = root / RUNTIME_TRANSITION_V104_FILENAME
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    controller_path = Path(__file__).resolve()
    writer_path = Path(plan.get("storage_runtime_source_inventory", {}).get(GUARDED_WRITER_REL, {}).get("path", "")).resolve()
    history_path = Path(single.__file__).resolve()
    current = {
        BATCH_CONTROLLER_REL: _sha256(controller_path),
        GUARDED_WRITER_REL: _sha256(writer_path),
        SINGLE_DATE_CONTROLLER_REL: _sha256(history_path),
    }
    parent_path = root / RUNTIME_TRANSITION_V103_FILENAME
    checks = (
        transition.get("schema") == RUNTIME_TRANSITION_V104_SCHEMA,
        transition.get("campaign_id") == plan.get("campaign_id"),
        Path(transition.get("batch_root", "")).resolve() == root.resolve(),
        Path(transition.get("campaign_plan_path", "")).resolve() == plan_path,
        transition.get("campaign_plan_physical_sha256") == _sha256(plan_path),
        transition.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"),
        transition.get("source_calendar_sha256") == plan.get("source_calendar_sha256"),
        Path(transition.get("parent_transition_path", "")).resolve() == parent_path.resolve(),
        transition.get("parent_transition_physical_sha256") == _sha256(parent_path),
        transition.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256"),
        transition.get("parent_controller_sha256") == parent.get("successor_controller_sha256"),
        transition.get("parent_guarded_writer_sha256") == parent.get("successor_guarded_writer_sha256"),
        transition.get("parent_single_date_controller_sha256") == parent.get("successor_single_date_controller_sha256"),
        Path(transition.get("successor_controller_path", "")).resolve() == controller_path,
        Path(transition.get("successor_guarded_writer_path", "")).resolve() == writer_path,
        Path(transition.get("successor_single_date_controller_path", "")).resolve() == history_path,
        (allow_successor_controller_mismatch or
         transition.get("successor_controller_sha256") == current[BATCH_CONTROLLER_REL]),
        transition.get("successor_guarded_writer_sha256") == current[GUARDED_WRITER_REL],
        transition.get("successor_single_date_controller_sha256") == current[SINGLE_DATE_CONTROLLER_REL],
    )
    if not all(checks):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_BINDING_INVALID")
    inventory = transition.get("successor_storage_runtime_source_inventory")
    base = plan.get("storage_runtime_source_inventory")
    previous = parent.get("successor_storage_runtime_source_inventory")
    expected_keys = set(base or {}) | {SINGLE_DATE_CONTROLLER_REL}
    if (not isinstance(inventory, dict) or set(inventory) != expected_keys or
            not isinstance(previous, dict) or set(previous) != expected_keys):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_INVENTORY_INVALID")
    for relative, record in (base or {}).items():
        old, new = previous.get(relative, {}), inventory.get(relative, {})
        path = Path(record.get("path", "")).resolve()
        if Path(old.get("path", "")).resolve() != path or Path(new.get("path", "")).resolve() != path:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_INVENTORY_PATH_INVALID:" + relative)
        if relative in {BATCH_CONTROLLER_REL, GUARDED_WRITER_REL}:
            actual_successor = (transition.get("successor_controller_sha256")
                                if relative == BATCH_CONTROLLER_REL else current[relative])
            if (old.get("sha256") != transition.get("parent_controller_sha256" if relative == BATCH_CONTROLLER_REL else "parent_guarded_writer_sha256") or
                    new.get("sha256") != actual_successor):
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_SOURCE_IDENTITY_INVALID:" + relative)
        elif old != record or new != record or _sha256(path) != record.get("sha256"):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_SOURCE_IDENTITY_INVALID:" + relative)
    single_record = inventory[SINGLE_DATE_CONTROLLER_REL]
    if (Path(single_record.get("path", "")).resolve() != history_path or
            single_record.get("sha256") != current[SINGLE_DATE_CONTROLLER_REL]):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_SINGLE_CONTROLLER_INVALID")
    rows = manifest.get("dates", [])
    ordered = [row.get("date") for row in rows]
    activation = transition.get("activation_date")
    expected_activation = next((row.get("date") for row in rows if row.get("status") != "COMPLETE_VERIFIED"), None)
    evidence = transition.get("completed_prefix_evidence")
    parent_evidence = parent.get("completed_prefix_evidence", [])
    if (ordered != [row.get("date") for row in plan.get("campaign_dates", [])] or
            (not allow_successor_controller_mismatch and activation != expected_activation) or activation not in ordered or
            transition.get("activation_date_index") != ordered.index(activation) or
            not isinstance(evidence, list) or len(evidence) != ordered.index(activation) or
            transition.get("completed_prefix_count") != len(evidence) or
            transition.get("completed_prefix_last_date") != (evidence[-1]["date"] if evidence else None) or
            evidence[:len(parent_evidence)] != parent_evidence or
            transition.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(evidence)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_COMPLETED_PREFIX_INVALID")
    _verify_reusable_transition_prefix(root, manifest, activation, evidence)
    return transition


def _transition_progress_outputs(ledger: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Reproduce the campaign progress snapshot's output aggregation exactly."""
    outputs: dict[str, dict[str, Any]] = {}
    for stage, stage_row in ledger.get("stages", {}).items():
        for output in stage_row.get("outputs", []):
            resolved = str(Path(output["path"]).resolve())
            item = {"path": resolved, "bytes": output["bytes"],
                    "sha256": output["sha256"], "stage": int(stage)}
            previous = outputs.get(resolved)
            if previous and previous["sha256"] != item["sha256"]:
                raise BatchError("RUNTIME_TRANSITION_DATE_OUTPUT_CONFLICT:" + resolved)
            # Match _date_snapshot: duplicate identical references keep the
            # later stage as their canonical progress owner.
            outputs[resolved] = item
    output_rows = sorted(outputs.values(), key=lambda item: item["path"])
    stage_outputs = [
        {"stage": int(stage), "status": stage_row.get("status", "UNKNOWN"),
         "outputs": stage_row.get("outputs", []), "error": stage_row.get("error")}
        for stage, stage_row in sorted(ledger.get("stages", {}).items(), key=lambda pair: int(pair[0]))
    ]
    return output_rows, stage_outputs


def _transition_date_evidence_from_receipt(root: Path, manifest: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """Bind one already completed date from its durable ledger and archive receipt.

    The receipt was emitted only after decoded-hash verification. This transition
    rechecks its canonical/physical identity and every stored archive byte without
    decompressing the completed campaign prefix again.
    """
    from tools.workflow.historical_replay import historical_storage_retention_v100 as retention

    date_value = row["date"]
    if row.get("status") != "COMPLETE_VERIFIED":
        raise BatchError("RUNTIME_TRANSITION_DATE_NOT_COMPLETE:" + date_value)
    manifest_path, payload, manifest_sha = single._date_manifest(date_value)
    if (manifest_sha != row.get("source_manifest_sha256") or
            _canonical_sha(payload) != row.get("source_payload_identity")):
        raise BatchError("RUNTIME_TRANSITION_DATE_SOURCE_BINDING_CHANGED:" + date_value)
    run_root = root / f"run_{date_value}"
    ledger_path = run_root / "workflow_ledger_v100.json"
    ledger = single._read_ledger(run_root)
    if (ledger.get("status") != "COMPLETE_VERIFIED" or ledger.get("decision_date") != date_value or
            ledger.get("source_manifest_sha256") != manifest_sha):
        raise BatchError("RUNTIME_TRANSITION_DATE_LEDGER_INVALID:" + date_value)
    output_rows, stage_outputs = _transition_progress_outputs(ledger)
    if (output_rows != row.get("outputs") or stage_outputs != row.get("stage_outputs")):
        raise BatchError("RUNTIME_TRANSITION_DATE_PROGRESS_OUTPUT_MISMATCH:" + date_value)

    receipt_path = run_root / retention.ZSTD_RECEIPT_NAME
    if receipt_path.is_symlink() or not receipt_path.is_file():
        raise BatchError("RUNTIME_TRANSITION_DATE_RETENTION_RECEIPT_MISSING:" + date_value)
    receipt_bytes = receipt_path.read_bytes()
    receipt_sha = hashlib.sha256(receipt_bytes).hexdigest()
    try:
        receipt = json.loads(receipt_bytes)
    except json.JSONDecodeError as exc:
        raise BatchError("RUNTIME_TRANSITION_DATE_RETENTION_RECEIPT_INVALID:" + date_value) from exc
    supplied = receipt.pop("canonical_sha256", None)
    retained = row.get("storage_retention") or {}
    if (supplied != _canonical_sha(receipt) or retained.get("journal_sha256") != receipt_sha or
            receipt.get("status") != "COMPLETE_VERIFIED" or receipt.get("decision_date") != date_value or
            receipt.get("source_manifest_sha256") != manifest_sha or
            receipt.get("ledger_physical_sha256") != _sha256(ledger_path) or
            receipt.get("ledger_canonical_sha256") != ledger.get("ledger_sha256") or
            receipt.get("raw_removal_performed") is not True or
            retained.get("status") != "COMPLETE_VERIFIED" or retained.get("raw_removal_performed") is not True):
        raise BatchError("RUNTIME_TRANSITION_DATE_RETENTION_RECEIPT_BINDING_INVALID:" + date_value)

    expected_archives = {item["path"]: item for item in output_rows if Path(item["path"]).suffix.lower() == ".jsonl"}
    seen_archives: set[str] = set()
    for archived in receipt.get("files", []):
        logical = str(Path(archived.get("logical_path", "")).resolve())
        expected = expected_archives.get(logical)
        archive_path = (run_root / archived.get("archive_relative_path", "")).resolve()
        try:
            archive_path.relative_to(run_root.resolve())
        except ValueError as exc:
            raise BatchError("RUNTIME_TRANSITION_DATE_ARCHIVE_ESCAPES_RUN:" + date_value) from exc
        if (expected is None or logical in seen_archives or
                archived.get("raw_bytes") != expected["bytes"] or
                archived.get("raw_sha256") != expected["sha256"] or
                archive_path.is_symlink() or not archive_path.is_file() or
                archive_path.stat().st_size != archived.get("stored_bytes") or
                _sha256(archive_path) != archived.get("stored_sha256")):
            raise BatchError("RUNTIME_TRANSITION_DATE_ARCHIVE_BINDING_INVALID:" + date_value)
        seen_archives.add(logical)
    if seen_archives != set(expected_archives):
        raise BatchError("RUNTIME_TRANSITION_DATE_ARCHIVE_SET_INCOMPLETE:" + date_value)
    return {
        "date": date_value,
        "source_manifest_sha256": manifest_sha,
        "source_payload_identity": row["source_payload_identity"],
        "ledger_physical_sha256": _sha256(ledger_path),
        "ledger_canonical_sha256": ledger["ledger_sha256"],
        "outputs_canonical_sha256": _canonical_sha(output_rows),
        "stage_outputs_canonical_sha256": _canonical_sha(stage_outputs),
        "retention_receipt_path": str(receipt_path.resolve()),
        "retention_receipt_sha256": receipt_sha,
        "archived_output_count": len(seen_archives),
        "raw_removal_verified": True,
    }


def _read_transition_v105(root: Path) -> dict[str, Any]:
    path = root / RUNTIME_TRANSITION_V105_FILENAME
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V105_MISSING_OR_LINKED")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V105_RECORD_INVALID") from exc
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V105_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _validate_runtime_transition_v105(root: Path, plan: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    transition = _read_transition_v105(root)
    parent = _validate_runtime_transition_v104(
        root, plan, manifest, allow_successor_controller_mismatch=True,
    )
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    parent_path = root / RUNTIME_TRANSITION_V104_FILENAME
    controller_path = Path(__file__).resolve()
    writer_path = Path(plan.get("storage_runtime_source_inventory", {}).get(GUARDED_WRITER_REL, {}).get("path", "")).resolve()
    history_path = Path(single.__file__).resolve()
    current = {
        BATCH_CONTROLLER_REL: _sha256(controller_path),
        GUARDED_WRITER_REL: _sha256(writer_path),
        SINGLE_DATE_CONTROLLER_REL: _sha256(history_path),
    }
    checks = (
        transition.get("schema") == RUNTIME_TRANSITION_V105_SCHEMA,
        transition.get("campaign_id") == plan.get("campaign_id"),
        Path(transition.get("batch_root", "")).resolve() == root.resolve(),
        Path(transition.get("campaign_plan_path", "")).resolve() == plan_path,
        transition.get("campaign_plan_physical_sha256") == _sha256(plan_path),
        transition.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"),
        transition.get("source_calendar_sha256") == plan.get("source_calendar_sha256"),
        Path(transition.get("parent_transition_path", "")).resolve() == parent_path.resolve(),
        transition.get("parent_transition_physical_sha256") == _sha256(parent_path),
        transition.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256"),
        transition.get("parent_controller_sha256") == parent.get("successor_controller_sha256"),
        transition.get("parent_guarded_writer_sha256") == parent.get("successor_guarded_writer_sha256"),
        transition.get("parent_single_date_controller_sha256") == parent.get("successor_single_date_controller_sha256"),
        Path(transition.get("successor_controller_path", "")).resolve() == controller_path,
        Path(transition.get("successor_guarded_writer_path", "")).resolve() == writer_path,
        Path(transition.get("successor_single_date_controller_path", "")).resolve() == history_path,
        transition.get("successor_controller_sha256") == current[BATCH_CONTROLLER_REL],
        transition.get("successor_guarded_writer_sha256") == current[GUARDED_WRITER_REL],
        transition.get("successor_single_date_controller_sha256") == current[SINGLE_DATE_CONTROLLER_REL],
    )
    if not all(checks):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V105_BINDING_INVALID")
    previous = parent.get("successor_storage_runtime_source_inventory")
    inventory = transition.get("successor_storage_runtime_source_inventory")
    base = plan.get("storage_runtime_source_inventory")
    expected_keys = set(base or {}) | {SINGLE_DATE_CONTROLLER_REL}
    if (not isinstance(previous, dict) or set(previous) != expected_keys or
            not isinstance(inventory, dict) or set(inventory) != expected_keys):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V105_INVENTORY_INVALID")
    for relative in expected_keys:
        old, new = previous.get(relative, {}), inventory.get(relative, {})
        if Path(old.get("path", "")).resolve() != Path(new.get("path", "")).resolve():
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V105_SOURCE_PATH_CHANGED:" + relative)
        if relative == BATCH_CONTROLLER_REL:
            valid = (old.get("sha256") == transition.get("parent_controller_sha256") and
                     new.get("sha256") == current[relative])
        else:
            source_path = Path(new.get("path", "")).resolve()
            expected_sha = current.get(relative)
            if expected_sha is None:
                expected_sha = _sha256(source_path) if source_path.is_file() and not source_path.is_symlink() else None
            valid = (old == new and source_path.is_file() and not source_path.is_symlink() and
                     new.get("sha256") == expected_sha)
        if not valid:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V105_SOURCE_IDENTITY_INVALID:" + relative)
    rows = manifest.get("dates", [])
    ordered = [row.get("date") for row in rows]
    activation = transition.get("activation_date")
    expected_activation = next((row.get("date") for row in rows if row.get("status") != "COMPLETE_VERIFIED"), None)
    evidence = transition.get("completed_prefix_evidence")
    parent_evidence = parent.get("completed_prefix_evidence", [])
    if (ordered != [row.get("date") for row in plan.get("campaign_dates", [])] or
            activation != expected_activation or activation not in ordered or
            transition.get("activation_date_index") != ordered.index(activation) or
            not isinstance(evidence, list) or len(evidence) != ordered.index(activation) or
            transition.get("completed_prefix_count") != len(evidence) or
            transition.get("completed_prefix_last_date") != (evidence[-1]["date"] if evidence else None) or
            evidence[:len(parent_evidence)] != parent_evidence or
            transition.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(evidence)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V105_COMPLETED_PREFIX_INVALID")
    _verify_reusable_transition_prefix(root, manifest, activation, evidence)
    return transition


def _read_transition_v106(root: Path) -> dict[str, Any]:
    path = root / RUNTIME_TRANSITION_V106_FILENAME
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V106_MISSING_OR_LINKED")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V106_RECORD_INVALID") from exc
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V106_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _validate_historically_bound_transition_prefix(
    transition: dict[str, Any], plan: dict[str, Any], manifest: dict[str, Any],
    parent_evidence: list[dict[str, Any]], error_code: str,
) -> tuple[str, list[dict[str, Any]]]:
    """Validate a transition's fixed prefix without tying it to today's next date."""
    rows = manifest.get("dates", [])
    ordered = [row.get("date") for row in rows]
    activation = transition.get("activation_date")
    evidence = transition.get("completed_prefix_evidence")
    if (ordered != [row.get("date") for row in plan.get("campaign_dates", [])] or
            activation not in ordered or
            transition.get("activation_date_index") != ordered.index(activation) or
            not isinstance(evidence, list) or len(evidence) != ordered.index(activation) or
            transition.get("completed_prefix_count") != len(evidence) or
            transition.get("completed_prefix_last_date") != (evidence[-1]["date"] if evidence else None) or
            evidence[:len(parent_evidence)] != parent_evidence or
            transition.get("completed_prefix_evidence_canonical_sha256") != _canonical_sha(evidence)):
        raise BatchError(error_code)
    for row, identity in zip(rows[:ordered.index(activation)], evidence):
        if (row.get("status") != "COMPLETE_VERIFIED" or
                identity.get("date") != row.get("date") or
                identity.get("source_manifest_sha256") != row.get("source_manifest_sha256") or
                identity.get("source_payload_identity") != row.get("source_payload_identity")):
            raise BatchError(error_code)
    return activation, evidence


def _validate_runtime_transition_v106(root: Path, plan: dict[str, Any], manifest: dict[str, Any], *,
                                      candidate: dict[str, Any] | None = None,
                                      allow_successor_controller_mismatch: bool = False) -> dict[str, Any]:
    transition = candidate if candidate is not None else _read_transition_v106(root)
    parent = _validate_runtime_transition_v104(
        root, plan, manifest, allow_successor_controller_mismatch=True,
    )
    superseded = _read_transition_v105(root)
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    parent_path = root / RUNTIME_TRANSITION_V104_FILENAME
    superseded_path = root / RUNTIME_TRANSITION_V105_FILENAME
    controller_path = Path(__file__).resolve()
    writer_path = Path(plan.get("storage_runtime_source_inventory", {}).get(GUARDED_WRITER_REL, {}).get("path", "")).resolve()
    history_path = Path(single.__file__).resolve()
    current = {
        BATCH_CONTROLLER_REL: _sha256(controller_path),
        GUARDED_WRITER_REL: _sha256(writer_path),
        SINGLE_DATE_CONTROLLER_REL: _sha256(history_path),
    }
    checks = (
        transition.get("schema") == RUNTIME_TRANSITION_V106_SCHEMA,
        transition.get("campaign_id") == plan.get("campaign_id"),
        Path(transition.get("batch_root", "")).resolve() == root.resolve(),
        Path(transition.get("campaign_plan_path", "")).resolve() == plan_path,
        transition.get("campaign_plan_physical_sha256") == _sha256(plan_path),
        transition.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"),
        transition.get("source_calendar_sha256") == plan.get("source_calendar_sha256"),
        Path(transition.get("parent_transition_path", "")).resolve() == parent_path.resolve(),
        transition.get("parent_transition_physical_sha256") == _sha256(parent_path),
        transition.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256"),
        transition.get("superseded_transition_path", "") and
        Path(transition.get("superseded_transition_path", "")).resolve() == superseded_path.resolve(),
        transition.get("superseded_transition_physical_sha256") == _sha256(superseded_path),
        transition.get("superseded_transition_canonical_sha256") == superseded.get("canonical_sha256"),
        transition.get("superseded_transition_rejection") == "CAMPAIGN_RUNTIME_TRANSITION_V105_BINDING_INVALID",
        superseded.get("schema") == RUNTIME_TRANSITION_V105_SCHEMA,
        superseded.get("campaign_id") == plan.get("campaign_id"),
        superseded.get("successor_controller_sha256") != current[BATCH_CONTROLLER_REL],
        transition.get("parent_controller_sha256") == parent.get("successor_controller_sha256"),
        transition.get("parent_guarded_writer_sha256") == parent.get("successor_guarded_writer_sha256"),
        transition.get("parent_single_date_controller_sha256") == parent.get("successor_single_date_controller_sha256"),
        Path(transition.get("successor_controller_path", "")).resolve() == controller_path,
        (allow_successor_controller_mismatch or
         transition.get("successor_controller_sha256") == current[BATCH_CONTROLLER_REL]),
        Path(transition.get("successor_guarded_writer_path", "")).resolve() == writer_path,
        transition.get("successor_guarded_writer_sha256") == current[GUARDED_WRITER_REL],
        Path(transition.get("successor_single_date_controller_path", "")).resolve() == history_path,
        transition.get("successor_single_date_controller_sha256") == current[SINGLE_DATE_CONTROLLER_REL],
    )
    if not all(checks):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V106_BINDING_INVALID")

    previous = parent.get("successor_storage_runtime_source_inventory")
    inventory = transition.get("successor_storage_runtime_source_inventory")
    base = plan.get("storage_runtime_source_inventory")
    expected_keys = set(base or {}) | {SINGLE_DATE_CONTROLLER_REL}
    if (not isinstance(previous, dict) or set(previous) != expected_keys or
            not isinstance(inventory, dict) or set(inventory) != expected_keys):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V106_INVENTORY_INVALID")
    for relative in expected_keys:
        old, new = previous.get(relative, {}), inventory.get(relative, {})
        if Path(old.get("path", "")).resolve() != Path(new.get("path", "")).resolve():
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V106_SOURCE_PATH_CHANGED:" + relative)
        if relative == BATCH_CONTROLLER_REL:
            expected_current = (transition.get("successor_controller_sha256")
                                if allow_successor_controller_mismatch else current[relative])
            valid = (old.get("sha256") == transition.get("parent_controller_sha256") and
                     new.get("sha256") == expected_current)
        else:
            source_path = Path(new.get("path", "")).resolve()
            expected_sha = current.get(relative)
            if expected_sha is None:
                expected_sha = _sha256(source_path) if source_path.is_file() and not source_path.is_symlink() else None
            valid = (old == new and source_path.is_file() and not source_path.is_symlink() and
                     new.get("sha256") == expected_sha)
        if not valid:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V106_SOURCE_IDENTITY_INVALID:" + relative)

    parent_evidence = parent.get("completed_prefix_evidence", [])
    activation, evidence = _validate_historically_bound_transition_prefix(
        transition, plan, manifest, parent_evidence,
        "CAMPAIGN_RUNTIME_TRANSITION_V106_COMPLETED_PREFIX_INVALID",
    )
    _verify_reusable_transition_prefix(root, manifest, activation, evidence)
    return transition


def prepare_runtime_transition_v105(output_root: Path) -> dict[str, Any]:
    """Append a control-only transition after fixing campaign date namespace scope."""
    root = single.ensure_owned_root(output_root)
    with _controller_lock():
        manifest = _read_manifest(root)
        _validate_calendar_binding(manifest)
        binding = manifest.get("campaign_plan") or {}
        plan_path = Path(binding.get("path", "")).resolve()
        if binding.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_V110_CAMPAIGN")
        plan, rows = _load_campaign_plan(
            plan_path, transition_root=root, allow_transition_successor_preparation=True,
        )
        if (binding.get("physical_sha256") != _sha256(plan_path) or
                binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                manifest.get("batch_id") != plan.get("campaign_id") or
                [row.get("date") for row in manifest.get("dates", [])] != [row.get("date") for row in rows]):
            raise BatchError("RUNTIME_TRANSITION_PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID")
        if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_STOPPED_CAMPAIGN_OWNER")
        parent = _validate_runtime_transition_v104(
            root, plan, manifest, allow_successor_controller_mismatch=True,
        )
        target = root / RUNTIME_TRANSITION_V105_FILENAME
        if target.exists():
            return _validate_runtime_transition_v105(root, plan, manifest)
        activation = next((row.get("date") for row in manifest["dates"]
                          if row.get("status") != "COMPLETE_VERIFIED"), None)
        if activation is None:
            raise BatchError("RUNTIME_TRANSITION_NO_UNFINISHED_DATE")
        ordered = [row.get("date") for row in manifest["dates"]]
        parent_activation = parent.get("activation_date")
        parent_index = parent.get("activation_date_index")
        parent_evidence = parent.get("completed_prefix_evidence", [])
        if (parent_activation not in ordered or parent_index != ordered.index(parent_activation) or
                len(parent_evidence) != parent_index):
            raise BatchError("RUNTIME_TRANSITION_V105_PARENT_PREFIX_SCOPE_INVALID")
        _verify_reusable_transition_prefix(root, manifest, parent_activation, parent_evidence)

        incremental_rows = [row for row in manifest["dates"]
                            if parent_activation <= row.get("date", "") < activation]
        incremental = [_transition_date_evidence_from_receipt(root, manifest, row)
                       for row in incremental_rows]
        evidence = [*parent_evidence, *incremental]
        if len(evidence) != ordered.index(activation):
            raise BatchError("RUNTIME_TRANSITION_V105_COMPLETED_PREFIX_COUNT_INVALID")
        _verify_reusable_transition_prefix(root, manifest, activation, evidence)

        controller_path = Path(__file__).resolve()
        writer_path = Path(plan["storage_runtime_source_inventory"][GUARDED_WRITER_REL]["path"]).resolve()
        history_path = Path(single.__file__).resolve()
        successor_inventory = json.loads(json.dumps(parent["successor_storage_runtime_source_inventory"]))
        old_controller = successor_inventory.get(BATCH_CONTROLLER_REL, {})
        if (Path(old_controller.get("path", "")).resolve() != controller_path or
                not isinstance(old_controller.get("sha256"), str)):
            raise BatchError("RUNTIME_TRANSITION_V105_PARENT_CONTROLLER_INVENTORY_INVALID")
        successor_inventory[BATCH_CONTROLLER_REL]["sha256"] = _sha256(controller_path)
        if (Path(successor_inventory.get(GUARDED_WRITER_REL, {}).get("path", "")).resolve() != writer_path or
                successor_inventory.get(GUARDED_WRITER_REL, {}).get("sha256") != _sha256(writer_path) or
                Path(successor_inventory.get(SINGLE_DATE_CONTROLLER_REL, {}).get("path", "")).resolve() != history_path or
                successor_inventory.get(SINGLE_DATE_CONTROLLER_REL, {}).get("sha256") != _sha256(history_path)):
            raise BatchError("RUNTIME_TRANSITION_V105_UNCHANGED_SOURCE_BINDING_INVALID")
        transition = {
            "schema": RUNTIME_TRANSITION_V105_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(plan_path),
            "campaign_plan_physical_sha256": _sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "parent_transition_path": str((root / RUNTIME_TRANSITION_V104_FILENAME).resolve()),
            "parent_transition_physical_sha256": _sha256(root / RUNTIME_TRANSITION_V104_FILENAME),
            "parent_transition_canonical_sha256": parent["canonical_sha256"],
            "parent_controller_sha256": parent["successor_controller_sha256"],
            "parent_guarded_writer_sha256": parent["successor_guarded_writer_sha256"],
            "parent_single_date_controller_sha256": parent["successor_single_date_controller_sha256"],
            "successor_controller_path": str(controller_path),
            "successor_controller_sha256": _sha256(controller_path),
            "successor_guarded_writer_path": str(writer_path),
            "successor_guarded_writer_sha256": _sha256(writer_path),
            "successor_single_date_controller_path": str(history_path),
            "successor_single_date_controller_sha256": _sha256(history_path),
            "successor_storage_runtime_source_inventory": successor_inventory,
            "activation_date": activation,
            "activation_date_index": ordered.index(activation),
            "completed_prefix_last_date": evidence[-1]["date"] if evidence else None,
            "completed_prefix_count": len(evidence),
            "completed_prefix_evidence": evidence,
            "completed_prefix_evidence_canonical_sha256": _canonical_sha(evidence),
            "created_utc": _now(),
        }
        transition["canonical_sha256"] = _canonical_sha(transition)
        progress_path = root / "batch_progress_v100.json"
        progress_sha_before = _sha256(progress_path)
        _atomic_json(target, transition)
        if _sha256(progress_path) != progress_sha_before:
            raise BatchError("RUNTIME_TRANSITION_V105_PROGRESS_CHANGED_DURING_PUBLICATION")
        return _validate_runtime_transition_v105(root, plan, manifest)


def prepare_runtime_transition_v106(output_root: Path) -> dict[str, Any]:
    """Bind the corrected controller while retaining the failed v105 record."""
    root = single.ensure_owned_root(output_root)
    with _controller_lock():
        manifest = _read_manifest(root)
        _validate_calendar_binding(manifest)
        binding = manifest.get("campaign_plan") or {}
        plan_path = Path(binding.get("path", "")).resolve()
        if binding.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_V110_CAMPAIGN")
        plan, rows = _load_campaign_plan(
            plan_path, transition_root=root, allow_transition_successor_preparation=True,
        )
        if (binding.get("physical_sha256") != _sha256(plan_path) or
                binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                manifest.get("batch_id") != plan.get("campaign_id") or
                [row.get("date") for row in manifest.get("dates", [])] != [row.get("date") for row in rows]):
            raise BatchError("RUNTIME_TRANSITION_PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID")
        if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_STOPPED_CAMPAIGN_OWNER")
        parent = _validate_runtime_transition_v104(
            root, plan, manifest, allow_successor_controller_mismatch=True,
        )
        superseded_path = root / RUNTIME_TRANSITION_V105_FILENAME
        superseded = _read_transition_v105(root)
        target = root / RUNTIME_TRANSITION_V106_FILENAME
        if target.exists():
            return _validate_runtime_transition_v106(root, plan, manifest)
        activation = next((row.get("date") for row in manifest["dates"]
                          if row.get("status") != "COMPLETE_VERIFIED"), None)
        if activation is None:
            raise BatchError("RUNTIME_TRANSITION_NO_UNFINISHED_DATE")
        if superseded.get("successor_controller_sha256") == _sha256(Path(__file__).resolve()):
            raise BatchError("RUNTIME_TRANSITION_V105_NOT_A_STALE_CANDIDATE")
        ordered = [row.get("date") for row in manifest["dates"]]
        parent_activation = parent.get("activation_date")
        parent_index = parent.get("activation_date_index")
        parent_evidence = parent.get("completed_prefix_evidence", [])
        if (parent_activation not in ordered or parent_index != ordered.index(parent_activation) or
                len(parent_evidence) != parent_index):
            raise BatchError("RUNTIME_TRANSITION_V106_PARENT_PREFIX_SCOPE_INVALID")
        _verify_reusable_transition_prefix(root, manifest, parent_activation, parent_evidence)
        incremental_rows = [row for row in manifest["dates"]
                            if parent_activation <= row.get("date", "") < activation]
        evidence = [*parent_evidence,
                    *[_transition_date_evidence_from_receipt(root, manifest, row) for row in incremental_rows]]
        if len(evidence) != ordered.index(activation):
            raise BatchError("RUNTIME_TRANSITION_V106_COMPLETED_PREFIX_COUNT_INVALID")

        controller_path = Path(__file__).resolve()
        writer_path = Path(plan["storage_runtime_source_inventory"][GUARDED_WRITER_REL]["path"]).resolve()
        history_path = Path(single.__file__).resolve()
        successor_inventory = json.loads(json.dumps(parent["successor_storage_runtime_source_inventory"]))
        previous_controller = successor_inventory.get(BATCH_CONTROLLER_REL, {})
        if (Path(previous_controller.get("path", "")).resolve() != controller_path or
                not isinstance(previous_controller.get("sha256"), str)):
            raise BatchError("RUNTIME_TRANSITION_V106_PARENT_CONTROLLER_INVENTORY_INVALID")
        successor_inventory[BATCH_CONTROLLER_REL]["sha256"] = _sha256(controller_path)
        transition = {
            "schema": RUNTIME_TRANSITION_V106_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(plan_path),
            "campaign_plan_physical_sha256": _sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "parent_transition_path": str((root / RUNTIME_TRANSITION_V104_FILENAME).resolve()),
            "parent_transition_physical_sha256": _sha256(root / RUNTIME_TRANSITION_V104_FILENAME),
            "parent_transition_canonical_sha256": parent["canonical_sha256"],
            "parent_controller_sha256": parent["successor_controller_sha256"],
            "parent_guarded_writer_sha256": parent["successor_guarded_writer_sha256"],
            "parent_single_date_controller_sha256": parent["successor_single_date_controller_sha256"],
            "superseded_transition_path": str(superseded_path.resolve()),
            "superseded_transition_physical_sha256": _sha256(superseded_path),
            "superseded_transition_canonical_sha256": superseded["canonical_sha256"],
            "superseded_transition_rejection": "CAMPAIGN_RUNTIME_TRANSITION_V105_BINDING_INVALID",
            "successor_controller_path": str(controller_path),
            "successor_controller_sha256": _sha256(controller_path),
            "successor_guarded_writer_path": str(writer_path),
            "successor_guarded_writer_sha256": _sha256(writer_path),
            "successor_single_date_controller_path": str(history_path),
            "successor_single_date_controller_sha256": _sha256(history_path),
            "successor_storage_runtime_source_inventory": successor_inventory,
            "activation_date": activation,
            "activation_date_index": ordered.index(activation),
            "completed_prefix_last_date": evidence[-1]["date"] if evidence else None,
            "completed_prefix_count": len(evidence),
            "completed_prefix_evidence": evidence,
            "completed_prefix_evidence_canonical_sha256": _canonical_sha(evidence),
            "created_utc": _now(),
        }
        transition["canonical_sha256"] = _canonical_sha(transition)
        # Validate the full candidate before publishing its immutable path.
        _validate_runtime_transition_v106(root, plan, manifest, candidate=transition)
        progress_path = root / "batch_progress_v100.json"
        progress_sha_before = _sha256(progress_path)
        _atomic_json(target, transition)
        if _sha256(progress_path) != progress_sha_before:
            raise BatchError("RUNTIME_TRANSITION_V106_PROGRESS_CHANGED_DURING_PUBLICATION")
        return _validate_runtime_transition_v106(root, plan, manifest)


def _read_transition_v107(root: Path) -> dict[str, Any]:
    path = root / RUNTIME_TRANSITION_V107_FILENAME
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V107_MISSING_OR_LINKED")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V107_RECORD_INVALID") from exc
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V107_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _validate_runtime_transition_v107(root: Path, plan: dict[str, Any], manifest: dict[str, Any], *,
                                      candidate: dict[str, Any] | None = None) -> dict[str, Any]:
    transition = candidate if candidate is not None else _read_transition_v107(root)
    parent = _validate_runtime_transition_v106(
        root, plan, manifest, allow_successor_controller_mismatch=True,
    )
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    parent_path = root / RUNTIME_TRANSITION_V106_FILENAME
    controller_path = Path(__file__).resolve()
    writer_path = Path(plan.get("storage_runtime_source_inventory", {}).get(GUARDED_WRITER_REL, {}).get("path", "")).resolve()
    history_path = Path(single.__file__).resolve()
    current = {
        BATCH_CONTROLLER_REL: _sha256(controller_path),
        GUARDED_WRITER_REL: _sha256(writer_path),
        SINGLE_DATE_CONTROLLER_REL: _sha256(history_path),
    }
    checks = (
        transition.get("schema") == RUNTIME_TRANSITION_V107_SCHEMA,
        transition.get("campaign_id") == plan.get("campaign_id"),
        Path(transition.get("batch_root", "")).resolve() == root.resolve(),
        Path(transition.get("campaign_plan_path", "")).resolve() == plan_path,
        transition.get("campaign_plan_physical_sha256") == _sha256(plan_path),
        transition.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"),
        transition.get("source_calendar_sha256") == plan.get("source_calendar_sha256"),
        Path(transition.get("parent_transition_path", "")).resolve() == parent_path.resolve(),
        transition.get("parent_transition_physical_sha256") == _sha256(parent_path),
        transition.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256"),
        transition.get("parent_controller_sha256") == parent.get("successor_controller_sha256"),
        transition.get("parent_guarded_writer_sha256") == parent.get("successor_guarded_writer_sha256"),
        transition.get("parent_single_date_controller_sha256") == parent.get("successor_single_date_controller_sha256"),
        Path(transition.get("successor_controller_path", "")).resolve() == controller_path,
        transition.get("successor_controller_sha256") == current[BATCH_CONTROLLER_REL],
        Path(transition.get("successor_guarded_writer_path", "")).resolve() == writer_path,
        transition.get("successor_guarded_writer_sha256") == current[GUARDED_WRITER_REL],
        Path(transition.get("successor_single_date_controller_path", "")).resolve() == history_path,
        transition.get("successor_single_date_controller_sha256") == current[SINGLE_DATE_CONTROLLER_REL],
    )
    if not all(checks):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V107_BINDING_INVALID")

    previous = parent.get("successor_storage_runtime_source_inventory")
    inventory = transition.get("successor_storage_runtime_source_inventory")
    base = plan.get("storage_runtime_source_inventory")
    expected_keys = set(base or {}) | {SINGLE_DATE_CONTROLLER_REL}
    if (not isinstance(previous, dict) or set(previous) != expected_keys or
            not isinstance(inventory, dict) or set(inventory) != expected_keys):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V107_INVENTORY_INVALID")
    for relative in expected_keys:
        old, new = previous.get(relative, {}), inventory.get(relative, {})
        if Path(old.get("path", "")).resolve() != Path(new.get("path", "")).resolve():
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V107_SOURCE_PATH_CHANGED:" + relative)
        if relative == BATCH_CONTROLLER_REL:
            valid = (old.get("sha256") == transition.get("parent_controller_sha256") and
                     new.get("sha256") == current[relative])
        else:
            source_path = Path(new.get("path", "")).resolve()
            expected_sha = current.get(relative)
            if expected_sha is None:
                expected_sha = _sha256(source_path) if source_path.is_file() and not source_path.is_symlink() else None
            valid = (old == new and source_path.is_file() and not source_path.is_symlink() and
                     new.get("sha256") == expected_sha)
        if not valid:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V107_SOURCE_IDENTITY_INVALID:" + relative)

    activation, evidence = _validate_historically_bound_transition_prefix(
        transition, plan, manifest, parent.get("completed_prefix_evidence", []),
        "CAMPAIGN_RUNTIME_TRANSITION_V107_COMPLETED_PREFIX_INVALID",
    )
    _verify_reusable_transition_prefix(root, manifest, activation, evidence)
    return transition


def prepare_runtime_transition_v107(output_root: Path) -> dict[str, Any]:
    """Append a restart binding whose completed prefix is fixed at publication."""
    root = single.ensure_owned_root(output_root)
    with _controller_lock():
        manifest = _read_manifest(root)
        _validate_calendar_binding(manifest)
        binding = manifest.get("campaign_plan") or {}
        plan_path = Path(binding.get("path", "")).resolve()
        if binding.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_V110_CAMPAIGN")
        plan, rows = _load_campaign_plan(
            plan_path, transition_root=root, allow_transition_successor_preparation=True,
        )
        if (binding.get("physical_sha256") != _sha256(plan_path) or
                binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                manifest.get("batch_id") != plan.get("campaign_id") or
                [row.get("date") for row in manifest.get("dates", [])] != [row.get("date") for row in rows]):
            raise BatchError("RUNTIME_TRANSITION_PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID")
        if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_STOPPED_CAMPAIGN_OWNER")
        parent = _validate_runtime_transition_v106(
            root, plan, manifest, allow_successor_controller_mismatch=True,
        )
        target = root / RUNTIME_TRANSITION_V107_FILENAME
        if target.exists():
            return _validate_runtime_transition_v107(root, plan, manifest)
        activation = next((row.get("date") for row in manifest["dates"]
                          if row.get("status") != "COMPLETE_VERIFIED"), None)
        if activation is None:
            raise BatchError("RUNTIME_TRANSITION_NO_UNFINISHED_DATE")
        ordered = [row.get("date") for row in manifest["dates"]]
        parent_activation = parent.get("activation_date")
        parent_index = parent.get("activation_date_index")
        parent_evidence = parent.get("completed_prefix_evidence", [])
        if (parent_activation not in ordered or parent_index != ordered.index(parent_activation) or
                len(parent_evidence) != parent_index):
            raise BatchError("RUNTIME_TRANSITION_V107_PARENT_PREFIX_SCOPE_INVALID")
        _verify_reusable_transition_prefix(root, manifest, parent_activation, parent_evidence)
        incremental_rows = [row for row in manifest["dates"]
                            if parent_activation <= row.get("date", "") < activation]
        evidence = [*parent_evidence,
                    *[_transition_date_evidence_from_receipt(root, manifest, row) for row in incremental_rows]]
        if len(evidence) != ordered.index(activation):
            raise BatchError("RUNTIME_TRANSITION_V107_COMPLETED_PREFIX_COUNT_INVALID")

        controller_path = Path(__file__).resolve()
        writer_path = Path(plan["storage_runtime_source_inventory"][GUARDED_WRITER_REL]["path"]).resolve()
        history_path = Path(single.__file__).resolve()
        successor_inventory = json.loads(json.dumps(parent["successor_storage_runtime_source_inventory"]))
        previous_controller = successor_inventory.get(BATCH_CONTROLLER_REL, {})
        if (Path(previous_controller.get("path", "")).resolve() != controller_path or
                not isinstance(previous_controller.get("sha256"), str)):
            raise BatchError("RUNTIME_TRANSITION_V107_PARENT_CONTROLLER_INVENTORY_INVALID")
        successor_inventory[BATCH_CONTROLLER_REL]["sha256"] = _sha256(controller_path)
        transition = {
            "schema": RUNTIME_TRANSITION_V107_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(plan_path),
            "campaign_plan_physical_sha256": _sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "parent_transition_path": str((root / RUNTIME_TRANSITION_V106_FILENAME).resolve()),
            "parent_transition_physical_sha256": _sha256(root / RUNTIME_TRANSITION_V106_FILENAME),
            "parent_transition_canonical_sha256": parent["canonical_sha256"],
            "parent_controller_sha256": parent["successor_controller_sha256"],
            "parent_guarded_writer_sha256": parent["successor_guarded_writer_sha256"],
            "parent_single_date_controller_sha256": parent["successor_single_date_controller_sha256"],
            "successor_controller_path": str(controller_path),
            "successor_controller_sha256": _sha256(controller_path),
            "successor_guarded_writer_path": str(writer_path),
            "successor_guarded_writer_sha256": _sha256(writer_path),
            "successor_single_date_controller_path": str(history_path),
            "successor_single_date_controller_sha256": _sha256(history_path),
            "successor_storage_runtime_source_inventory": successor_inventory,
            "activation_date": activation,
            "activation_date_index": ordered.index(activation),
            "completed_prefix_last_date": evidence[-1]["date"] if evidence else None,
            "completed_prefix_count": len(evidence),
            "completed_prefix_evidence": evidence,
            "completed_prefix_evidence_canonical_sha256": _canonical_sha(evidence),
            "created_utc": _now(),
        }
        transition["canonical_sha256"] = _canonical_sha(transition)
        _validate_runtime_transition_v107(root, plan, manifest, candidate=transition)
        progress_path = root / "batch_progress_v100.json"
        progress_sha_before = _sha256(progress_path)
        _atomic_json(target, transition)
        if _sha256(progress_path) != progress_sha_before:
            raise BatchError("RUNTIME_TRANSITION_V107_PROGRESS_CHANGED_DURING_PUBLICATION")
        return _validate_runtime_transition_v107(root, plan, manifest)


def _read_runtime_transition(root: Path) -> dict[str, Any]:
    path = root / RUNTIME_TRANSITION_FILENAME
    if path.is_symlink() or not path.is_file():
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_MISSING_OR_LINKED")
    value = json.loads(path.read_text(encoding="utf-8"))
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical_sha(value):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _validate_runtime_transition(root: Path, plan: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    if (root / RUNTIME_TRANSITION_V107_FILENAME).is_file():
        return _validate_runtime_transition_v107(root, plan, manifest)
    if (root / RUNTIME_TRANSITION_V106_FILENAME).is_file():
        return _validate_runtime_transition_v106(root, plan, manifest)
    if (root / RUNTIME_TRANSITION_V105_FILENAME).is_file():
        return _validate_runtime_transition_v105(root, plan, manifest)
    if (root / RUNTIME_TRANSITION_V104_FILENAME).is_file():
        return _validate_runtime_transition_v104(root, plan, manifest)
    if (root / RUNTIME_TRANSITION_V103_FILENAME).is_file():
        return _validate_runtime_transition_v103(root, plan, manifest)
    if (root / RUNTIME_TRANSITION_V102_FILENAME).is_file():
        return _validate_runtime_transition_v102(root, plan, manifest)
    if (root / RUNTIME_TRANSITION_V101_FILENAME).is_file():
        return _validate_runtime_transition_v101(root, plan, manifest)
    transition = _read_runtime_transition(root)
    plan_path = Path(manifest.get("campaign_plan", {}).get("path", "")).resolve()
    current_controller_path = Path(__file__).resolve()
    current_controller_sha = _sha256(current_controller_path)
    if (transition.get("schema") != RUNTIME_TRANSITION_SCHEMA or
            transition.get("campaign_id") != plan.get("campaign_id") or
            Path(transition.get("batch_root", "")).resolve() != root.resolve() or
            Path(transition.get("campaign_plan_path", "")).resolve() != plan_path or
            transition.get("campaign_plan_physical_sha256") != _sha256(plan_path) or
            transition.get("campaign_plan_canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
            transition.get("predecessor_controller_path") != str(current_controller_path) or
            transition.get("predecessor_controller_sha256") != plan.get("campaign_controller_sha256") or
            transition.get("successor_controller_path") != str(current_controller_path) or
            transition.get("successor_controller_sha256") != current_controller_sha or
            transition.get("source_calendar_sha256") != plan.get("source_calendar_sha256")):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_BINDING_INVALID")
    inventory = plan.get("storage_runtime_source_inventory")
    successor_inventory = transition.get("successor_storage_runtime_source_inventory")
    if not isinstance(inventory, dict) or not isinstance(successor_inventory, dict) or set(inventory) != set(successor_inventory):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_INVENTORY_INVALID")
    for relative, record in inventory.items():
        actual = successor_inventory.get(relative, {})
        expected_path = Path(record.get("path", "")).resolve()
        if Path(actual.get("path", "")).resolve() != expected_path:
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_INVENTORY_PATH_CHANGED:" + relative)
        if relative == BATCH_CONTROLLER_REL:
            if record.get("sha256") != plan.get("campaign_controller_sha256") or actual.get("sha256") != current_controller_sha:
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_CONTROLLER_HASH_INVALID")
        elif actual != record or not expected_path.is_file() or _sha256(expected_path) != record.get("sha256"):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_UNRELATED_SOURCE_CHANGED:" + relative)
    activation_date = transition.get("activation_date")
    rows = manifest.get("dates", [])
    ordered_dates = [row.get("date") for row in rows]
    if (activation_date not in ordered_dates or ordered_dates != [item.get("date") for item in plan.get("campaign_dates", [])] or
            transition.get("activation_date_index") != ordered_dates.index(activation_date)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_DATE_SCOPE_INVALID")
    expected_prefix = _transition_prefix_projection(manifest, activation_date)
    if (transition.get("last_completed_date_before_transition") != (expected_prefix[-1]["date"] if expected_prefix else None) or
            transition.get("completed_prefix_count") != len(expected_prefix) or
            transition.get("completed_prefix_canonical_sha256") != _canonical_sha(expected_prefix)):
        raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_COMPLETED_PREFIX_CHANGED")
    return transition


def prepare_runtime_transition(output_root: Path, *, expected_predecessor_sha256: str) -> dict[str, Any]:
    """Bind only the batch-controller source transition; never edits the plan or progress ledger."""
    root = single.ensure_owned_root(output_root)
    with _controller_lock():
        manifest = _read_manifest(root)
        _validate_calendar_binding(manifest)
        binding = manifest.get("campaign_plan") or {}
        plan_path = Path(binding.get("path", "")).resolve()
        if binding.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_V110_CAMPAIGN")
        plan, rows = _load_campaign_plan(plan_path, allow_unbound_batch_controller=True)
        if (expected_predecessor_sha256 != plan.get("campaign_controller_sha256") or
                binding.get("physical_sha256") != _sha256(plan_path) or
                binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                manifest.get("batch_id") != plan.get("campaign_id") or
                manifest.get("compression_policy") != plan.get("storage_profile", {}).get("compression_policy") or
                [row.get("date") for row in manifest.get("dates", [])] != [row.get("date") for row in rows]):
            raise BatchError("RUNTIME_TRANSITION_PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID")
        if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_STOPPED_CAMPAIGN_OWNER")
        activation_date = manifest.get("active_date") or next(
            (row["date"] for row in manifest["dates"] if row.get("status") != "COMPLETE_VERIFIED"), None
        )
        if activation_date is None:
            raise BatchError("RUNTIME_TRANSITION_NO_UNFINISHED_DATE")
        ordered_dates = [row["date"] for row in manifest["dates"]]
        if activation_date != next((row["date"] for row in manifest["dates"] if row.get("status") != "COMPLETE_VERIFIED"), None):
            raise BatchError("RUNTIME_TRANSITION_ACTIVATION_DATE_NOT_EARLIEST_INCOMPLETE")
        completed_prefix = _transition_prefix_projection(manifest, activation_date)
        successor_inventory = json.loads(json.dumps(plan["storage_runtime_source_inventory"]))
        current_sha = _sha256(Path(__file__).resolve())
        if (BATCH_CONTROLLER_REL not in successor_inventory or
                successor_inventory[BATCH_CONTROLLER_REL].get("sha256") != plan.get("campaign_controller_sha256") or
                current_sha == plan.get("campaign_controller_sha256")):
            raise BatchError("RUNTIME_TRANSITION_CONTROLLER_PREDECESSOR_INVALID")
        successor_inventory[BATCH_CONTROLLER_REL]["sha256"] = current_sha
        transition = {
            "schema": RUNTIME_TRANSITION_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(plan_path),
            "campaign_plan_physical_sha256": _sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "predecessor_controller_path": str(Path(__file__).resolve()),
            "predecessor_controller_sha256": plan["campaign_controller_sha256"],
            "successor_controller_path": str(Path(__file__).resolve()),
            "successor_controller_sha256": current_sha,
            "successor_storage_runtime_source_inventory": successor_inventory,
            "activation_date": activation_date,
            "activation_date_index": ordered_dates.index(activation_date),
            "last_completed_date_before_transition": completed_prefix[-1]["date"] if completed_prefix else None,
            "completed_prefix_count": len(completed_prefix),
            "completed_prefix_canonical_sha256": _canonical_sha(completed_prefix),
            "created_utc": _now(),
        }
        transition["canonical_sha256"] = _canonical_sha(transition)
        existing_path = root / RUNTIME_TRANSITION_FILENAME
        if existing_path.exists():
            existing = _read_runtime_transition(root)
            for key in ("schema", "campaign_id", "campaign_plan_physical_sha256", "predecessor_controller_sha256", "successor_controller_sha256", "activation_date", "completed_prefix_canonical_sha256"):
                if existing.get(key) != transition.get(key):
                    raise BatchError("CONFLICTING_CAMPAIGN_RUNTIME_TRANSITION")
            _validate_runtime_transition(root, plan, manifest)
            return existing
        _atomic_json(existing_path, transition)
        _validate_runtime_transition(root, plan, manifest)
        return transition


def prepare_runtime_transition_v101(output_root: Path) -> dict[str, Any]:
    """Append a verified transition after the legacy mutable-report projection drifted."""
    root = single.ensure_owned_root(output_root)
    with _controller_lock():
        manifest = _read_manifest(root)
        _validate_calendar_binding(manifest)
        binding = manifest.get("campaign_plan") or {}
        plan_path = Path(binding.get("path", "")).resolve()
        if binding.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_V110_CAMPAIGN")
        plan, rows = _load_campaign_plan(plan_path, allow_unbound_batch_controller=True)
        if (binding.get("physical_sha256") != _sha256(plan_path) or
                binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                manifest.get("batch_id") != plan.get("campaign_id") or
                [row.get("date") for row in manifest.get("dates", [])] != [row.get("date") for row in rows]):
            raise BatchError("RUNTIME_TRANSITION_PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID")
        if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_STOPPED_CAMPAIGN_OWNER")
        parent_path = root / RUNTIME_TRANSITION_FILENAME
        parent = _read_runtime_transition(root)
        current_sha = _sha256(Path(__file__).resolve())
        if (parent.get("successor_controller_sha256") != PREVIOUS_TRANSITION_CONTROLLER_SHA256 or
                current_sha == PREVIOUS_TRANSITION_CONTROLLER_SHA256):
            raise BatchError("RUNTIME_TRANSITION_V101_PARENT_CONTROLLER_INVALID")
        activation = next((row["date"] for row in manifest["dates"]
                          if row.get("status") != "COMPLETE_VERIFIED"), None)
        if activation is None:
            raise BatchError("RUNTIME_TRANSITION_NO_UNFINISHED_DATE")
        ordered_dates = [row["date"] for row in manifest["dates"]]
        prefix = _transition_prefix_evidence(root, manifest, activation)
        successor_inventory = json.loads(json.dumps(plan["storage_runtime_source_inventory"]))
        if BATCH_CONTROLLER_REL not in successor_inventory:
            raise BatchError("RUNTIME_TRANSITION_V101_CONTROLLER_NOT_IN_INVENTORY")
        successor_inventory[BATCH_CONTROLLER_REL]["sha256"] = current_sha
        # Preserve the legacy digest and its mismatch as evidence; the new record
        # binds freshly verified immutable ledger/output/archive identities.
        legacy_projection = _transition_prefix_projection(manifest, parent["activation_date"])
        transition = {
            "schema": RUNTIME_TRANSITION_V101_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(plan_path),
            "campaign_plan_physical_sha256": _sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "parent_transition_path": str(parent_path.resolve()),
            "parent_transition_physical_sha256": _sha256(parent_path),
            "parent_transition_canonical_sha256": parent["canonical_sha256"],
            "parent_successor_controller_sha256": parent["successor_controller_sha256"],
            "successor_controller_path": str(Path(__file__).resolve()),
            "successor_controller_sha256": current_sha,
            "successor_storage_runtime_source_inventory": successor_inventory,
            "activation_date": activation,
            "activation_date_index": ordered_dates.index(activation),
            "completed_prefix_last_date": prefix[-1]["date"] if prefix else None,
            "completed_prefix_count": len(prefix),
            "completed_prefix_evidence": prefix,
            "completed_prefix_evidence_canonical_sha256": _canonical_sha(prefix),
            "legacy_prefix_reconciliation": {
                "parent_activation_date": parent["activation_date"],
                "parent_stored_canonical_sha256": parent["completed_prefix_canonical_sha256"],
                "current_legacy_projection_canonical_sha256": _canonical_sha(legacy_projection),
                "legacy_projection_mismatch_preserved": True,
                "reason": "Legacy projection included mutable retention receipt hashes and storage reports; current immutable evidence was independently revalidated.",
            },
            "created_utc": _now(),
        }
        transition["canonical_sha256"] = _canonical_sha(transition)
        target = root / RUNTIME_TRANSITION_V101_FILENAME
        if target.exists():
            existing = _read_transition_v101(root)
            stable_keys = (
                "schema", "campaign_id", "batch_root", "campaign_plan_path",
                "campaign_plan_physical_sha256", "campaign_plan_canonical_sha256",
                "source_calendar_sha256", "parent_transition_physical_sha256",
                "parent_transition_canonical_sha256", "parent_successor_controller_sha256",
                "successor_controller_path", "successor_controller_sha256",
                "successor_storage_runtime_source_inventory", "activation_date",
                "activation_date_index", "completed_prefix_last_date",
                "completed_prefix_count", "completed_prefix_evidence",
                "completed_prefix_evidence_canonical_sha256", "legacy_prefix_reconciliation",
            )
            if any(existing.get(key) != transition.get(key) for key in stable_keys):
                raise BatchError("CONFLICTING_CAMPAIGN_RUNTIME_TRANSITION_V101")
            _validate_runtime_transition_v101(root, plan, manifest)
            return existing
        _atomic_json(target, transition)
        _validate_runtime_transition_v101(root, plan, manifest)
        return transition


def prepare_runtime_transition_v102(output_root: Path) -> dict[str, Any]:
    """Append a same-campaign transition for the guarded writer's retry/recovery fix."""
    root = single.ensure_owned_root(output_root)
    with _controller_lock():
        manifest = _read_manifest(root)
        _validate_calendar_binding(manifest)
        binding = manifest.get("campaign_plan") or {}
        plan_path = Path(binding.get("path", "")).resolve()
        if binding.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_V110_CAMPAIGN")
        plan, rows = _load_campaign_plan(
            plan_path, allow_unbound_batch_controller=True,
            allow_unbound_guarded_writer=True,
        )
        if (binding.get("physical_sha256") != _sha256(plan_path) or
                binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                manifest.get("batch_id") != plan.get("campaign_id") or
                [row.get("date") for row in manifest.get("dates", [])] != [row.get("date") for row in rows]):
            raise BatchError("RUNTIME_TRANSITION_PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID")
        if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_STOPPED_CAMPAIGN_OWNER")
        parent_path = root / RUNTIME_TRANSITION_V101_FILENAME
        parent = _read_transition_v101(root)
        current_controller = Path(__file__).resolve()
        current_writer = Path(plan["storage_runtime_source_inventory"][GUARDED_WRITER_REL]["path"]).resolve()
        current_controller_sha = _sha256(current_controller)
        current_writer_sha = _sha256(current_writer)
        if (parent.get("successor_controller_sha256") != PREVIOUS_TRANSITION_V101_CONTROLLER_SHA256 or
                parent.get("successor_storage_runtime_source_inventory", {}).get(GUARDED_WRITER_REL, {}).get("sha256") !=
                plan["storage_runtime_source_inventory"][GUARDED_WRITER_REL].get("sha256") or
                current_controller_sha == PREVIOUS_TRANSITION_V101_CONTROLLER_SHA256 or
                current_writer_sha == plan["storage_runtime_source_inventory"][GUARDED_WRITER_REL].get("sha256")):
            raise BatchError("RUNTIME_TRANSITION_V102_PREDECESSOR_RUNTIME_INVALID")
        activation = next((row["date"] for row in manifest["dates"]
                          if row.get("status") != "COMPLETE_VERIFIED"), None)
        if activation is None:
            raise BatchError("RUNTIME_TRANSITION_NO_UNFINISHED_DATE")
        ordered = [row["date"] for row in manifest["dates"]]
        evidence = _transition_prefix_evidence(root, manifest, activation)
        parent_evidence = parent.get("completed_prefix_evidence", [])
        if evidence[:len(parent_evidence)] != parent_evidence:
            raise BatchError("RUNTIME_TRANSITION_V102_PARENT_PREFIX_NOT_PRESERVED")
        successor_inventory = json.loads(json.dumps(parent["successor_storage_runtime_source_inventory"]))
        successor_inventory[BATCH_CONTROLLER_REL]["sha256"] = current_controller_sha
        successor_inventory[GUARDED_WRITER_REL]["sha256"] = current_writer_sha
        transition = {
            "schema": RUNTIME_TRANSITION_V102_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(plan_path),
            "campaign_plan_physical_sha256": _sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "parent_transition_path": str(parent_path.resolve()),
            "parent_transition_physical_sha256": _sha256(parent_path),
            "parent_transition_canonical_sha256": parent["canonical_sha256"],
            "parent_controller_sha256": parent["successor_controller_sha256"],
            "parent_guarded_writer_sha256": parent["successor_storage_runtime_source_inventory"][GUARDED_WRITER_REL]["sha256"],
            "successor_controller_path": str(current_controller),
            "successor_controller_sha256": current_controller_sha,
            "successor_guarded_writer_path": str(current_writer),
            "successor_guarded_writer_sha256": current_writer_sha,
            "successor_storage_runtime_source_inventory": successor_inventory,
            "activation_date": activation,
            "activation_date_index": ordered.index(activation),
            "completed_prefix_last_date": evidence[-1]["date"] if evidence else None,
            "completed_prefix_count": len(evidence),
            "completed_prefix_evidence": evidence,
            "completed_prefix_evidence_canonical_sha256": _canonical_sha(evidence),
            "created_utc": _now(),
        }
        transition["canonical_sha256"] = _canonical_sha(transition)
        target = root / RUNTIME_TRANSITION_V102_FILENAME
        if target.exists():
            existing = _read_transition_v102(root)
            stable_keys = tuple(key for key in transition if key != "created_utc" and key != "canonical_sha256")
            if any(existing.get(key) != transition.get(key) for key in stable_keys):
                raise BatchError("CONFLICTING_CAMPAIGN_RUNTIME_TRANSITION_V102")
            _validate_runtime_transition_v102(root, plan, manifest)
            return existing
        progress_sha_before = _sha256(root / "batch_progress_v100.json")
        _atomic_json(target, transition)
        if _sha256(root / "batch_progress_v100.json") != progress_sha_before:
            raise BatchError("RUNTIME_TRANSITION_V102_PROGRESS_CHANGED_DURING_PUBLICATION")
        _validate_runtime_transition_v102(root, plan, manifest,
                                          verified_prefix_evidence=evidence)
        return transition


def prepare_runtime_transition_v103(output_root: Path) -> dict[str, Any]:
    """Append a same-campaign transition binding the corrected single-date recovery controller."""
    root = single.ensure_owned_root(output_root)
    with _controller_lock():
        manifest = _read_manifest(root)
        _validate_calendar_binding(manifest)
        binding = manifest.get("campaign_plan") or {}
        plan_path = Path(binding.get("path", "")).resolve()
        if binding.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_V110_CAMPAIGN")
        plan, rows = _load_campaign_plan(
            plan_path, allow_unbound_batch_controller=True,
            allow_unbound_guarded_writer=True,
            allow_unbound_single_date_controller=True,
        )
        if (binding.get("physical_sha256") != _sha256(plan_path) or
                binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                manifest.get("batch_id") != plan.get("campaign_id") or
                [row.get("date") for row in manifest.get("dates", [])] != [row.get("date") for row in rows]):
            raise BatchError("RUNTIME_TRANSITION_PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID")
        if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_STOPPED_CAMPAIGN_OWNER")
        parent_path = root / RUNTIME_TRANSITION_V102_FILENAME
        parent = _read_transition_v102(root)
        parent_plan_path = Path(parent.get("campaign_plan_path", "")).resolve()
        if (parent.get("schema") != RUNTIME_TRANSITION_V102_SCHEMA or
                parent.get("campaign_id") != plan.get("campaign_id") or
                Path(parent.get("batch_root", "")).resolve() != root.resolve() or
                parent_plan_path != plan_path or
                parent.get("campaign_plan_physical_sha256") != _sha256(plan_path) or
                parent.get("campaign_plan_canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                parent.get("source_calendar_sha256") != plan.get("source_calendar_sha256")):
            raise BatchError("RUNTIME_TRANSITION_V103_PREDECESSOR_BINDING_INVALID")
        activation = next((row["date"] for row in manifest["dates"]
                          if row.get("status") != "COMPLETE_VERIFIED"), None)
        if activation is None:
            raise BatchError("RUNTIME_TRANSITION_NO_UNFINISHED_DATE")
        ordered = [row["date"] for row in manifest["dates"]]
        target = root / RUNTIME_TRANSITION_V103_FILENAME
        existing = _read_transition_v103(root) if target.exists() else None
        if existing is not None:
            if (existing.get("campaign_id") != plan.get("campaign_id") or
                    existing.get("campaign_plan_physical_sha256") != _sha256(plan_path) or
                    existing.get("campaign_plan_canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                    existing.get("activation_date") != activation):
                raise BatchError("CONFLICTING_CAMPAIGN_RUNTIME_TRANSITION_V103")
            evidence = existing.get("completed_prefix_evidence")
            if not isinstance(evidence, list):
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_PREFIX_EVIDENCE_INVALID")
            _verify_reusable_transition_prefix(root, manifest, activation, evidence)
        else:
            evidence = _transition_prefix_evidence(root, manifest, activation)
        parent_evidence = parent.get("completed_prefix_evidence", [])
        if evidence[:len(parent_evidence)] != parent_evidence:
            raise BatchError("RUNTIME_TRANSITION_V103_PARENT_PREFIX_NOT_PRESERVED")
        controller_path = Path(__file__).resolve()
        history_path = Path(single.__file__).resolve()
        writer_path = Path(plan["storage_runtime_source_inventory"][GUARDED_WRITER_REL]["path"]).resolve()
        successor_inventory = json.loads(json.dumps(parent["successor_storage_runtime_source_inventory"]))
        if (BATCH_CONTROLLER_REL not in successor_inventory or GUARDED_WRITER_REL not in successor_inventory or
                successor_inventory[BATCH_CONTROLLER_REL].get("sha256") != parent.get("successor_controller_sha256") or
                successor_inventory[GUARDED_WRITER_REL].get("sha256") != parent.get("successor_guarded_writer_sha256")):
            raise BatchError("RUNTIME_TRANSITION_V103_PARENT_SOURCE_INVENTORY_INVALID")
        successor_inventory[BATCH_CONTROLLER_REL]["sha256"] = _sha256(controller_path)
        successor_inventory[SINGLE_DATE_CONTROLLER_REL] = {
            "path": str(history_path), "sha256": _sha256(history_path),
        }
        transition = {
            "schema": RUNTIME_TRANSITION_V103_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(plan_path),
            "campaign_plan_physical_sha256": _sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "parent_transition_path": str(parent_path.resolve()),
            "parent_transition_physical_sha256": _sha256(parent_path),
            "parent_transition_canonical_sha256": parent["canonical_sha256"],
            "parent_controller_sha256": parent["successor_controller_sha256"],
            "parent_guarded_writer_sha256": parent["successor_guarded_writer_sha256"],
            "parent_single_date_controller_sha256": plan["single_date_controller_sha256"],
            "successor_controller_path": str(controller_path),
            "successor_controller_sha256": _sha256(controller_path),
            "successor_single_date_controller_path": str(history_path),
            "successor_single_date_controller_sha256": _sha256(history_path),
            "successor_guarded_writer_path": str(writer_path),
            "successor_guarded_writer_sha256": _sha256(writer_path),
            "successor_storage_runtime_source_inventory": successor_inventory,
            "activation_date": activation,
            "activation_date_index": ordered.index(activation),
            "completed_prefix_last_date": evidence[-1]["date"] if evidence else None,
            "completed_prefix_count": len(evidence),
            "completed_prefix_evidence": evidence,
            "completed_prefix_evidence_canonical_sha256": _canonical_sha(evidence),
            "created_utc": _now(),
        }
        if existing is not None:
            stable_keys = tuple(key for key in transition if key not in {
                "created_utc", "canonical_sha256", "successor_controller_sha256",
                "successor_storage_runtime_source_inventory", "superseded_candidate_evidence",
            })
            old_inventory = existing.get("successor_storage_runtime_source_inventory", {})
            new_inventory = transition.get("successor_storage_runtime_source_inventory", {})
            inventory_compatible = (
                isinstance(old_inventory, dict) and isinstance(new_inventory, dict) and
                set(old_inventory) == set(new_inventory) and
                all(old_inventory.get(key) == new_inventory.get(key)
                    for key in new_inventory if key != BATCH_CONTROLLER_REL) and
                isinstance(old_inventory.get(BATCH_CONTROLLER_REL), dict) and
                isinstance(new_inventory.get(BATCH_CONTROLLER_REL), dict) and
                Path(old_inventory[BATCH_CONTROLLER_REL].get("path", "")).resolve() ==
                Path(new_inventory[BATCH_CONTROLLER_REL].get("path", "")).resolve()
            )
            current_hash_matches = (
                existing.get("successor_controller_sha256") == transition.get("successor_controller_sha256") and
                old_inventory.get(BATCH_CONTROLLER_REL, {}).get("sha256") ==
                new_inventory.get(BATCH_CONTROLLER_REL, {}).get("sha256")
            )
            comparable_existing = {key: value for key, value in existing.items()
                                   if key not in {"created_utc", "canonical_sha256", "superseded_candidate_evidence"}}
            comparable_new = {key: value for key, value in transition.items()
                              if key not in {"created_utc", "canonical_sha256", "superseded_candidate_evidence"}}
            if comparable_existing == comparable_new and current_hash_matches:
                _validate_runtime_transition_v103(root, plan, manifest, verified_prefix_evidence=evidence)
                return existing
            if (any(existing.get(key) != transition.get(key) for key in stable_keys) or
                    not inventory_compatible or current_hash_matches):
                raise BatchError("CONFLICTING_CAMPAIGN_RUNTIME_TRANSITION_V103")
            previous_evidence = existing.get("superseded_candidate_evidence", [])
            if not isinstance(previous_evidence, list):
                raise BatchError("CONFLICTING_CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_CHAIN")
            old_bytes = target.read_bytes()
            old_physical = hashlib.sha256(old_bytes).hexdigest()
            old_canonical = existing.get("canonical_sha256")
            backup_name = f"batch_runtime_transition_v103_superseded_{old_physical[:16]}.json"
            backup_path = root / backup_name
            if backup_path.exists():
                if backup_path.is_symlink() or not backup_path.is_file() or backup_path.read_bytes() != old_bytes:
                    raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_TARGET_CONFLICT")
            else:
                pending = backup_path.with_name(backup_path.name + ".pending." + uuid.uuid4().hex[:12])
                with pending.open("xb") as stream:
                    stream.write(old_bytes)
                    stream.flush()
                    os.fsync(stream.fileno())
                _replace_with_bounded_retry(pending, backup_path)
            if _sha256(backup_path) != old_physical:
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_SUPERSEDED_COPY_MISMATCH")
            previous_evidence = [*previous_evidence, {
                "filename": backup_name,
                "physical_sha256": old_physical,
                "canonical_sha256": old_canonical,
            }]
            transition["superseded_candidate_evidence"] = previous_evidence
        transition["canonical_sha256"] = _canonical_sha(transition)
        if target.exists():
            if existing is None:
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_TARGET_CHANGED")
            target_bytes = target.read_bytes()
            expected_old_physical = hashlib.sha256(target_bytes).hexdigest()
            if not any(item.get("physical_sha256") == expected_old_physical
                       for item in transition.get("superseded_candidate_evidence", [])):
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V103_TARGET_CHANGED")
            progress_sha_before = _sha256(root / "batch_progress_v100.json")
            _atomic_json(target, transition)
        else:
            progress_sha_before = _sha256(root / "batch_progress_v100.json")
            _atomic_json(target, transition)
        if _sha256(root / "batch_progress_v100.json") != progress_sha_before:
            raise BatchError("RUNTIME_TRANSITION_V103_PROGRESS_CHANGED_DURING_PUBLICATION")
        _validate_runtime_transition_v103(root, plan, manifest, verified_prefix_evidence=evidence)
        return transition


def prepare_runtime_transition_v104(output_root: Path) -> dict[str, Any]:
    """Append a writer/controller identity transition at the next unfinished date."""
    root = single.ensure_owned_root(output_root)
    with _controller_lock():
        manifest = _read_manifest(root)
        _validate_calendar_binding(manifest)
        binding = manifest.get("campaign_plan") or {}
        plan_path = Path(binding.get("path", "")).resolve()
        if binding.get("schema") != CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_V110_CAMPAIGN")
        plan, rows = _load_campaign_plan(
            plan_path, transition_root=root, allow_transition_successor_preparation=True,
        )
        if (binding.get("physical_sha256") != _sha256(plan_path) or
                binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                manifest.get("batch_id") != plan.get("campaign_id") or
                [row.get("date") for row in manifest.get("dates", [])] != [row.get("date") for row in rows]):
            raise BatchError("RUNTIME_TRANSITION_PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID")
        if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
            raise BatchError("RUNTIME_TRANSITION_REQUIRES_STOPPED_CAMPAIGN_OWNER")
        parent = _validate_v103_parent_for_v104(root, plan, manifest)
        parent_evidence = parent.get("completed_prefix_evidence", [])
        activation = next((row.get("date") for row in manifest["dates"]
                          if row.get("status") != "COMPLETE_VERIFIED"), None)
        if activation is None:
            raise BatchError("RUNTIME_TRANSITION_NO_UNFINISHED_DATE")
        target = root / RUNTIME_TRANSITION_V104_FILENAME
        if target.exists():
            existing = _validate_runtime_transition_v104(root, plan, manifest)
            return existing

        parent_activation = parent.get("activation_date")
        parent_index = parent.get("activation_date_index")
        ordered = [row.get("date") for row in manifest["dates"]]
        if (parent_activation not in ordered or parent_index != ordered.index(parent_activation) or
                len(parent_evidence) != parent_index):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PARENT_PREFIX_SCOPE_INVALID")
        # The predecessor sidecar already byte-bound and decoded-verified the first
        # 108 retained dates. Reuse those hashes and fully qualify only the dates
        # completed since that transition, then recheck every physical receipt/archive.
        _verify_reusable_transition_prefix(root, manifest, parent_activation, parent_evidence)
        incremental_rows = [row for row in manifest["dates"]
                            if parent_activation <= row.get("date", "") < activation]
        incremental = _transition_prefix_evidence(root, {"dates": incremental_rows}, activation)
        evidence = [*parent_evidence, *incremental]
        if len(evidence) != ordered.index(activation):
            raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_COMPLETED_PREFIX_COUNT_INVALID")
        _verify_reusable_transition_prefix(root, manifest, activation, evidence)

        controller_path = Path(__file__).resolve()
        writer_path = Path(plan["storage_runtime_source_inventory"][GUARDED_WRITER_REL]["path"]).resolve()
        history_path = Path(single.__file__).resolve()
        parent_inventory = parent["successor_storage_runtime_source_inventory"]
        successor_inventory = json.loads(json.dumps(parent_inventory))
        for relative, path in ((BATCH_CONTROLLER_REL, controller_path), (GUARDED_WRITER_REL, writer_path)):
            record = successor_inventory.get(relative)
            if not isinstance(record, dict) or Path(record.get("path", "")).resolve() != path:
                raise BatchError("CAMPAIGN_RUNTIME_TRANSITION_V104_PARENT_SOURCE_INVENTORY_INVALID:" + relative)
            successor_inventory[relative]["sha256"] = _sha256(path)
        successor_inventory[SINGLE_DATE_CONTROLLER_REL] = {
            "path": str(history_path), "sha256": _sha256(history_path),
        }
        transition = {
            "schema": RUNTIME_TRANSITION_V104_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(plan_path),
            "campaign_plan_physical_sha256": _sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "parent_transition_path": str((root / RUNTIME_TRANSITION_V103_FILENAME).resolve()),
            "parent_transition_physical_sha256": _sha256(root / RUNTIME_TRANSITION_V103_FILENAME),
            "parent_transition_canonical_sha256": parent["canonical_sha256"],
            "parent_controller_sha256": parent["successor_controller_sha256"],
            "parent_guarded_writer_sha256": parent["successor_guarded_writer_sha256"],
            "parent_single_date_controller_sha256": parent["successor_single_date_controller_sha256"],
            "successor_controller_path": str(controller_path),
            "successor_controller_sha256": _sha256(controller_path),
            "successor_guarded_writer_path": str(writer_path),
            "successor_guarded_writer_sha256": _sha256(writer_path),
            "successor_single_date_controller_path": str(history_path),
            "successor_single_date_controller_sha256": _sha256(history_path),
            "successor_storage_runtime_source_inventory": successor_inventory,
            "activation_date": activation,
            "activation_date_index": ordered.index(activation),
            "completed_prefix_last_date": evidence[-1]["date"] if evidence else None,
            "completed_prefix_count": len(evidence),
            "completed_prefix_evidence": evidence,
            "completed_prefix_evidence_canonical_sha256": _canonical_sha(evidence),
            "created_utc": _now(),
        }
        transition["canonical_sha256"] = _canonical_sha(transition)
        progress_path = root / "batch_progress_v100.json"
        progress_sha_before = _sha256(progress_path)
        _atomic_json(target, transition)
        if _sha256(progress_path) != progress_sha_before:
            raise BatchError("RUNTIME_TRANSITION_V104_PROGRESS_CHANGED_DURING_PUBLICATION")
        return _validate_runtime_transition_v104(root, plan, manifest)


def _check_volume_budget(root: Path, manifest: dict[str, Any], operation: str,
                         reserve_bytes: int = 0, *, persist: bool = True) -> dict[str, Any]:
    state = manifest.get("volume_budget")
    if not isinstance(state, dict):
        if manifest.get("campaign_plan", {}).get("schema") == CAMPAIGN_SCHEMA_ZSTD_V110:
            raise BatchError("WHOLE_VOLUME_BUDGET_BASELINE_MISSING")
        return {}
    updated = volume_budget.check(state, root, operation=operation, reserve_bytes=reserve_bytes)
    manifest["volume_budget"] = updated
    if persist:
        manifest["storage_summary"] = _campaign_storage_metrics(root, manifest)
        _write_manifest(root, manifest)
    return updated


def _apply_completed_retention(root: Path, manifest: dict[str, Any], row: dict[str, Any], run_root: Path) -> None:
    policy = manifest.get("compression_policy", manifest.get("campaign_plan", {}).get("compression_policy", "NONE"))
    if policy == "NONE":
        return
    if policy not in {"NTFS_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V100", ZSTD_COMPRESSION_POLICY}:
        raise BatchError("BATCH_RETENTION_POLICY_UNSUPPORTED")
    from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
    try:
        snapshot = _date_snapshot(run_root, row["date"], row["source_manifest_sha256"])
        if snapshot.get("status") != "COMPLETE_VERIFIED" or len(snapshot.get("stage_statuses", {})) != 12:
            raise BatchError("RETENTION_REQUIRES_ALL_STAGES_COMPLETE_VERIFIED:" + row["date"])
        inventory_id = manifest.get("campaign_plan", {}).get("physical_sha256") or manifest["batch_id"]
        if policy == ZSTD_COMPRESSION_POLICY:
            ledger = single._read_ledger(run_root)
            # Reserve the archive operation's configured hard byte envelope;
            # compressed output can be slightly larger than its source.
            archive_reservation = int(manifest.get("maximum_archive_bytes_per_date", 20 * 1024**3))
            from tools.workflow.historical_replay.guarded_stage_output_writer_v101 import CHECK_MARGIN_BYTES
            _check_volume_budget(root, manifest, "ZSTD_ARCHIVE_START:" + row["date"],
                                 archive_reservation + CHECK_MARGIN_BYTES)
            result = retention.archive_completed_run_zstd(
                run_root, row["date"], row["source_manifest_sha256"],
                inventory_id=inventory_id,
                maximum_archive_bytes=manifest.get("maximum_archive_bytes_per_date", 20 * 1024**3),
                free_space_floor_bytes=single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES,
                space_guard=lambda _written: _check_volume_budget(root, manifest,
                    "ZSTD_ARCHIVE_PROGRESS:" + row["date"], CHECK_MARGIN_BYTES, persist=False),
            )
            if manifest.get("remove_raw_after_archive") is True:
                removal = retention.remove_archived_raw_outputs(
                    run_root, row["date"], row["source_manifest_sha256"], explicit_apply=True
                )
                result = retention.verify_zstd_retention(run_root, row["date"], row["source_manifest_sha256"])
                result["raw_removal_performed"] = removal["status"] == "RAW_REMOVAL_VERIFIED"
            journal = run_root / retention.ZSTD_RECEIPT_NAME
        else:
            journal = run_root / "storage_retention_journal_v100.json"
            result = retention.compress_completed_run(
                run_root, row["date"], row["source_manifest_sha256"], journal,
                inventory_id=inventory_id,
                free_space_floor_bytes=single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES,
            )
        checked = _date_snapshot(run_root, row["date"], row["source_manifest_sha256"])
        if checked.get("status") != "COMPLETE_VERIFIED":
            raise BatchError("POST_COMPRESSION_DATE_VALIDATION_FAILED:" + row["date"])
        row["actual_storage_bytes_on_disk"] = _directory_bytes(run_root)
        row["actual_allocated_bytes_on_disk"] = retention._directory_allocated(run_root)
        if manifest.get("remove_raw_after_archive") is True:
            manifest["conservative_retained_per_date_budget_bytes"] = max(
                int(manifest.get("conservative_retained_per_date_budget_bytes", 0)),
                row["actual_allocated_bytes_on_disk"] * 2,
            )
        row["storage_retention"] = {
            "policy_id": result.get("policy_id", ZSTD_COMPRESSION_POLICY), "journal_path": str(journal.resolve()),
            "journal_sha256": _sha256(journal), "eligible_file_count": len(result["files"]),
            "allocated_savings_bytes": result.get("total_allocated_savings_bytes"),
            "raw_logical_bytes": sum(item.get("raw_bytes", item.get("logical_bytes", 0)) for item in result["files"]),
            "archive_bytes": sum(item.get("stored_bytes", 0) for item in result["files"]),
            "raw_removal_performed": result.get("raw_removal_performed", manifest.get("remove_raw_after_archive", False)),
            "post_validator": result.get("post_validator"), "status": result["status"],
        }
        manifest["last_retention_completion"] = {"date": row["date"], **row["storage_retention"]}
        if manifest.get("campaign_plan"):
            manifest["storage_summary"] = _campaign_storage_metrics(root, manifest)
        _write_manifest(root, manifest)
    except KeyboardInterrupt:
        manifest["status"] = "RETENTION_INTERRUPTED"
        manifest["active_date"] = row["date"]
        manifest["retention_failure"] = {"date": row["date"], "status": "INTERRUPTED_RESUME_SAME_DATE", "timestamp_utc": _now()}
        _write_manifest(root, manifest)
        raise
    except Exception as exc:
        manifest["status"] = "RETENTION_BLOCKED"
        manifest["active_date"] = row["date"]
        manifest["retention_failure"] = {"date": row["date"], "type": type(exc).__name__,
                                          "message": str(exc)[:2000], "timestamp_utc": _now()}
        _write_manifest(root, manifest)
        raise


def _completed_zstd_retention_is_current(row: dict[str, Any], run_root: Path) -> bool:
    """Verify and reuse a completed archive receipt without rewriting it."""
    from tools.workflow.historical_replay import historical_storage_retention_v100 as retention

    receipt = run_root / retention.ZSTD_RECEIPT_NAME
    if not receipt.exists():
        return False
    if receipt.is_symlink() or not receipt.is_file():
        raise BatchError("COMPLETED_RETENTION_RECEIPT_INVALID:" + row["date"])
    recorded = row.get("storage_retention") or {}
    actual_receipt_sha = _sha256(receipt)
    if recorded.get("journal_sha256") != actual_receipt_sha:
        raise BatchError("COMPLETED_RETENTION_RECEIPT_BINDING_CHANGED:" + row["date"])
    result = retention.verify_zstd_retention(run_root, row["date"], row["source_manifest_sha256"])
    if (result.get("status") != "COMPLETE_VERIFIED" or
            recorded.get("status") != "COMPLETE_VERIFIED" or
            recorded.get("raw_removal_performed") is not True):
        raise BatchError("COMPLETED_RETENTION_RECEIPT_NOT_REUSABLE:" + row["date"])
    return True


def _pause_for_storage(root: Path, manifest: dict[str, Any], row: dict[str, Any], free_bytes: int, budget: int,
                       *, reason: str = "VOLUME_FLOOR_RESERVE_OR_DATE_BUDGET") -> dict[str, Any]:
    required = single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES + budget
    row["status"] = "PENDING" if not (root / f"run_{row['date']}" / "workflow_ledger_v100.json").is_file() else "INTERRUPTED"
    manifest["status"] = "STORAGE_PAUSED"
    manifest["active_date"] = row["date"]
    manifest["storage_pause"] = {
        "date": row["date"], "free_bytes": free_bytes, "required_free_bytes": required,
        "capacity_floor_bytes": single.CAPACITY_FLOOR_BYTES,
        "reserve_bytes": single.CAPACITY_RESERVE_BYTES,
        "conservative_date_budget_bytes": budget,
        "volume_budget": manifest.get("volume_budget"),
        "pause_reason": reason,
        "timestamp_utc": _now(),
        "resume_command": "ResumeBatch with the same OutputRoot after capacity is available.",
        "automatic_deletion": False,
    }
    manifest["storage_summary"] = _campaign_storage_metrics(root, manifest)
    _write_manifest(root, manifest)
    return manifest


def _operator_date_run_candidates(date_value: str, operator_root: Path | None = None) -> list[Path]:
    """Inspect the supported one-date and one-level campaign namespaces only."""
    base = Path(operator_root or single.RUNS_ROOT).resolve()
    candidates = [base / f"run_{date_value}_stage02_13", base / f"run_{date_value}"]
    try:
        children = sorted((item for item in base.iterdir() if item.is_dir() and not item.is_symlink()),
                          key=lambda item: item.name)
    except FileNotFoundError:
        children = []
    candidates.extend(child / f"run_{date_value}" for child in children)
    unique: dict[str, Path] = {}
    for candidate in candidates:
        unique[str(candidate.resolve())] = candidate
    return [unique[key] for key in sorted(unique)]


def _verify_no_external_date_run_conflict(date_value: str, campaign_run_root: Path) -> list[Path]:
    """Allow separate execution only alongside independently verified completed runs.

    Active, incomplete, malformed, or missing-ledger runs remain hard conflicts.
    A completed run is verified but never reused or moved into campaign history.
    """
    destination = Path(campaign_run_root).resolve()
    verified_completed: list[Path] = []
    for prior_root in _operator_date_run_candidates(date_value):
        if prior_root.resolve() == destination or not prior_root.exists():
            continue
        ledger_path = prior_root / "workflow_ledger_v100.json"
        if prior_root.is_symlink() or not prior_root.is_dir() or ledger_path.is_symlink() or not ledger_path.is_file():
            raise BatchError("DATE_PRIOR_OPERATOR_RUN_EVIDENCE_INCOMPLETE:" + str(prior_root))
        try:
            ledger = single._read_ledger(prior_root)
        except Exception as exc:
            raise BatchError("DATE_PRIOR_OPERATOR_RUN_LEDGER_INVALID:" + str(prior_root)) from exc
        if (ledger.get("decision_date") != date_value or
                Path(ledger.get("run_root", "")).resolve() != prior_root.resolve()):
            raise BatchError("DATE_PRIOR_OPERATOR_RUN_IDENTITY_MISMATCH:" + str(prior_root))
        identity = ledger.get("active_process")
        if isinstance(identity, dict) and single.process_is_same(identity):
            raise BatchError("DATE_PRIOR_OPERATOR_RUN_ACTIVE:" + str(prior_root))
        if ledger.get("status") != "COMPLETE_VERIFIED":
            raise BatchError("DATE_PRIOR_OPERATOR_RUN_NOT_COMPLETE:" + str(prior_root))
        try:
            single._verify_completed(ledger)
        except Exception as exc:
            raise BatchError("DATE_PRIOR_OPERATOR_RUN_OUTPUTS_UNVERIFIED:" + str(prior_root)) from exc
        verified_completed.append(prior_root.resolve())
    return verified_completed


@contextmanager
def _single_date_run_namespace(campaign_root: Path) -> Iterator[None]:
    """Scope the legacy single-run duplicate check to this campaign's owned root."""
    campaign_root = Path(campaign_root).resolve()
    global_root = Path(single.RUNS_ROOT).resolve()
    try:
        campaign_root.relative_to(global_root)
    except ValueError as exc:
        raise BatchError("CAMPAIGN_RUN_NAMESPACE_OUTSIDE_OPERATOR_ROOT") from exc
    if campaign_root == global_root or campaign_root.parent != global_root:
        raise BatchError("CAMPAIGN_RUN_NAMESPACE_DEPTH_INVALID")
    original = single.RUNS_ROOT
    single.RUNS_ROOT = campaign_root
    try:
        yield
    finally:
        single.RUNS_ROOT = original


def _execute_next(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    for row in manifest["dates"]:
        if _refresh_completed(root, manifest, row):
            run_root = root / f"run_{row['date']}"
            row["output_root"] = str(run_root.resolve())
            if manifest.get("compression_policy", "NONE") != "NONE":
                if not (manifest.get("compression_policy") == ZSTD_COMPRESSION_POLICY and
                        _completed_zstd_retention_is_current(row, run_root)):
                    _apply_completed_retention(root, manifest, row, run_root)
                    _write_manifest(root, manifest)
            continue
        run_root = root / f"run_{row['date']}"
        if manifest.get("campaign_plan"):
            metrics = _campaign_storage_metrics(root, manifest)
            budget = metrics["conservative_per_date_budget_bytes"]
            free = metrics["free_bytes"]
            retained_budget = int(manifest.get("conservative_retained_per_date_budget_bytes", budget))
            if free < single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES + budget:
                reason = "MINIMUM_FREE_FLOOR_OR_DATE_RESERVATION"
                return _pause_for_storage(root, manifest, row, free, budget, reason=reason)
            if manifest.get("volume_budget") is not None:
                try:
                    _check_volume_budget(root, manifest, "DATE_START:" + row["date"], budget)
                except volume_budget.VolumeBudgetExceeded as exc:
                    return _pause_for_storage(root, manifest, row, free, budget, reason=str(exc))
            manifest["storage_summary"] = metrics
            manifest["last_capacity_admission"] = {
                "free_bytes": free, "floor_bytes": single.CAPACITY_FLOOR_BYTES,
                "reserve_bytes": single.CAPACITY_RESERVE_BYTES,
                "conservative_date_budget_bytes": budget,
                "required_free_bytes": single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES + budget,
                "projected_campaign_storage_after_date_bytes": metrics["actual_storage_bytes_used"] + retained_budget,
                "date": row["date"], "timestamp_utc": _now(),
            }
            manifest["storage_pause"] = None
            _write_manifest(root, manifest)
        row["status"] = "RUNNING"
        row["output_root"] = str(run_root.resolve())
        row["failure"] = None
        manifest["active_date"] = row["date"]
        manifest["status"] = "RUNNING"
        manifest["active_process"] = single.process_identity()
        _write_manifest(root, manifest)
        try:
            try:
                manifest["last_capacity_admission"] = single._preflight_capacity(root)
                _write_manifest(root, manifest)
            except single.WorkflowError as capacity_exc:
                if manifest.get("campaign_plan") and "CAPACITY_FLOOR_OR_RESERVE_FAILED" in str(capacity_exc):
                    return _pause_for_storage(root, manifest, row, shutil.disk_usage(root).free,
                                              manifest["conservative_per_date_budget_bytes"])
                raise
            if run_root.exists():
                date_reservation = int(manifest.get("conservative_per_date_budget_bytes", 0))
                def stage_guard(operation: str, *, reserve_bytes: int | None = None) -> dict[str, Any]:
                    reservation = date_reservation if reserve_bytes is None else reserve_bytes
                    return _check_volume_budget(root, manifest, row["date"] + ":" + operation,
                                                reservation, persist=reserve_bytes is None)
                current = single._read_ledger(run_root)
                if current.get("status") == "COMPLETE_VERIFIED":
                    single._verify_completed(current)
                elif current.get("status") == "PENDING":
                    current["status"] = "INTERRUPTED"
                    current["termination"] = "BATCH_RECOVERED_PENDING_DATE_INITIALIZATION"
                    current.setdefault("recovery_actions", []).append({"action": "BATCH_RECOVERED_PENDING_DATE_INITIALIZATION", "timestamp_utc": _now()})
                    single._write_ledger(run_root, current)
                    guard = stage_guard if manifest.get("volume_budget") else None
                    single.resume(run_root, **({"storage_guard": guard} if guard else {}))
                elif current.get("status") in {"INTERRUPTED", "FAILED", "RUNNING"}:
                    guard = stage_guard if manifest.get("volume_budget") else None
                    single.resume(run_root, **({"storage_guard": guard} if guard else {}))
                else:
                    raise BatchError("DATE_RUN_STATE_NOT_RESUMABLE:" + str(current.get("status")))
            else:
                date_reservation = int(manifest.get("conservative_per_date_budget_bytes", 0))
                def stage_guard(operation: str, *, reserve_bytes: int | None = None) -> dict[str, Any]:
                    reservation = date_reservation if reserve_bytes is None else reserve_bytes
                    return _check_volume_budget(root, manifest, row["date"] + ":" + operation,
                                                reservation, persist=reserve_bytes is None)
                guard = stage_guard if manifest.get("volume_budget") else None
                _verify_no_external_date_run_conflict(row["date"], run_root)
                with _single_date_run_namespace(root):
                    single.run(row["date"], run_root, stop_after_stage=13,
                               **({"storage_guard": guard} if guard else {}))
            if not _refresh_completed(root, manifest, row):
                raise BatchError("DATE_DID_NOT_REACH_COMPLETE_VERIFIED:" + row["date"])
            row["completed_utc"] = _now()
            row["actual_storage_bytes_on_disk"] = _directory_bytes(run_root)
            if manifest.get("compression_policy", "NONE") != "NONE":
                from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
                row["actual_allocated_bytes_on_disk"] = retention._directory_allocated(run_root)
            if manifest.get("campaign_plan"):
                manifest["conservative_per_date_budget_bytes"] = max(
                    manifest["conservative_per_date_budget_bytes"],
                    row["actual_storage_bytes_on_disk"] * 2,
                )
            manifest["last_completed_date"] = row["date"]
            manifest["active_date"] = None
            if manifest.get("campaign_plan"):
                manifest["storage_summary"] = _campaign_storage_metrics(root, manifest)
            _write_manifest(root, manifest)
            if manifest.get("compression_policy", "NONE") != "NONE":
                _apply_completed_retention(root, manifest, row, run_root)
        except KeyboardInterrupt:
            try:
                if (run_root / "workflow_ledger_v100.json").is_file():
                    row.update(_date_snapshot(run_root, row["date"], row["source_manifest_sha256"]))
            except Exception as snapshot_exc:
                row["snapshot_error"] = str(snapshot_exc)[:1000]
            date_complete = False
            try:
                date_complete = single._read_ledger(run_root).get("status") == "COMPLETE_VERIFIED"
            except Exception:
                pass
            row["status"] = "COMPLETE_VERIFIED" if date_complete else "INTERRUPTED"
            row["failure"] = {"type": "KeyboardInterrupt", "message": "Operator interruption; resume through ResumeBatch.", "timestamp_utc": _now()}
            manifest["status"] = "RETENTION_INTERRUPTED" if date_complete else "INTERRUPTED"
            manifest["active_date"] = row["date"]
            manifest["failure"] = row["failure"]
            _write_manifest(root, manifest)
            raise
        except volume_budget.VolumeBudgetExceeded as exc:
            row["status"] = "INTERRUPTED"
            row["failure"] = {"type": type(exc).__name__, "message": str(exc), "timestamp_utc": _now()}
            manifest["status"] = "STORAGE_PAUSED"
            manifest["active_date"] = row["date"]
            manifest["storage_pause"] = {"date": row["date"], "pause_reason": str(exc),
                                          "automatic_deletion": False, "timestamp_utc": _now(),
                                          "resume_command": "resume-batch with the same --output-root"}
            manifest["storage_summary"] = _campaign_storage_metrics(root, manifest)
            _write_manifest(root, manifest)
            return manifest
        except Exception as exc:
            date_complete = False
            try:
                date_complete = single._read_ledger(run_root).get("status") == "COMPLETE_VERIFIED"
            except Exception:
                pass
            if date_complete and manifest.get("compression_policy", "NONE") != "NONE":
                _refresh_completed(root, manifest, row)
                row["status"] = "COMPLETE_VERIFIED"
                row["failure"] = None
                manifest["status"] = "RETENTION_BLOCKED"
                manifest["active_date"] = row["date"]
                manifest["retention_failure"] = {"date": row["date"], "type": type(exc).__name__,
                                                  "message": str(exc)[:2000], "timestamp_utc": _now()}
                _write_manifest(root, manifest)
                raise
            row["status"] = "FAILED"
            row["failure"] = {"type": type(exc).__name__, "message": str(exc)[:2000], "timestamp_utc": _now()}
            try:
                if (run_root / "workflow_ledger_v100.json").is_file():
                    row.update(_date_snapshot(run_root, row["date"], row["source_manifest_sha256"]))
                    row["status"] = "FAILED"
                    row["failure"] = {"type": type(exc).__name__, "message": str(exc)[:2000], "timestamp_utc": _now()}
            except Exception as snapshot_exc:
                row["failure"]["snapshot_error"] = str(snapshot_exc)[:1000]
            manifest["status"] = "FAILED"
            manifest["active_date"] = row["date"]
            manifest["failure"] = row["failure"]
            _write_manifest(root, manifest)
            raise
    manifest["status"] = "COMPLETE_VERIFIED"
    if manifest.get("campaign_plan") and manifest.get("blocked_source_date_count", 0):
        manifest["status"] = "COMPLETE_WITH_BLOCKED_SOURCE_EXCEPTIONS"
    manifest["active_date"] = None
    manifest["active_process"] = None
    manifest["failure"] = None
    manifest["completed_utc"] = _now()
    if manifest.get("campaign_plan"):
        manifest["storage_summary"] = _campaign_storage_metrics(root, manifest)
    _write_manifest(root, manifest)
    return manifest


def _acquire_and_execute(root: Path, *, resume_existing: bool) -> dict[str, Any]:
    root = single.ensure_owned_root(root, must_not_exist=not resume_existing)
    if not resume_existing:
        root.mkdir(parents=True, exist_ok=False)
    with _controller_lock():
        if resume_existing:
            manifest = _read_manifest(root)
            _validate_calendar_binding(manifest)
            if manifest.get("campaign_plan"):
                plan, rows = _load_campaign_plan(
                    Path(manifest["campaign_plan"]["path"]), transition_root=root,
                    transition_manifest=manifest,
                )
                binding = manifest["campaign_plan"]
                if (binding.get("physical_sha256") != _sha256(Path(binding["path"])) or
                        binding.get("canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
                        manifest.get("compression_policy", "NONE") != plan.get("storage_profile", {}).get("compression_policy", "NONE") or
                        manifest.get("maximum_archive_bytes_per_date", 20 * 1024**3) != plan.get("storage_profile", {}).get("maximum_archive_bytes_per_date", 20 * 1024**3) or
                        manifest.get("remove_raw_after_archive", False) != plan.get("storage_profile", {}).get("raw_removal_after_archive", False) or
                        (binding.get("schema") == CAMPAIGN_SCHEMA_ZSTD_V110 and
                         (manifest.get("volume_budget", {}).get("schema") != volume_budget.SCHEMA or
                          not manifest.get("volume_budget", {}).get("baseline_free_bytes") or
                          manifest.get("volume_budget", {}).get("minimum_free_bytes") != volume_budget.DEFAULT_MINIMUM_FREE_BYTES)) or
                        [row["date"] for row in manifest["dates"]] != [row["date"] for row in rows] or
                        manifest.get("unresolved_source_dates") != plan.get("unresolved_source_dates")):
                    raise BatchError("CAMPAIGN_PLAN_BINDING_CHANGED")
            if manifest.get("status") in {"COMPLETE_VERIFIED", "COMPLETE_WITH_BLOCKED_SOURCE_EXCEPTIONS"}:
                for row in manifest["dates"]:
                    if not _refresh_completed(root, manifest, row):
                        raise BatchError("COMPLETED_BATCH_DATE_FAILED_REVALIDATION:" + row["date"])
                    if manifest.get("compression_policy", "NONE") != "NONE":
                        run_root = root / f"run_{row['date']}"
                        _apply_completed_retention(root, manifest, row, run_root)
                return manifest
            manifest["recovery_history"] = manifest.get("recovery_history", []) + [{"observed_status": manifest.get("status"), "active_date": manifest.get("active_date"), "prior_owner": manifest.get("active_process"), "recovered_utc": _now()}]
            if manifest.get("campaign_plan") and manifest["campaign_plan"].get("schema") == CAMPAIGN_SCHEMA_ZSTD_V110:
                active_date = manifest.get("active_date") or next(
                    (item["date"] for item in manifest["dates"] if item.get("status") != "COMPLETE_VERIFIED"), None
                )
                if active_date:
                    from tools.workflow.historical_replay.guarded_stage_output_writer_v101 import recover_pending_outputs
                    engine_root = root / f"run_{active_date}" / "engine"
                    recovered = recover_pending_outputs(engine_root)
                    manifest.setdefault("storage_pending_recovery_history", []).append(
                        {"date": active_date, **recovered, "timestamp_utc": _now()}
                    )
                    _write_manifest(root, manifest)
                try:
                    _check_volume_budget(root, manifest, "RESUME_BATCH_PREFLIGHT")
                except volume_budget.VolumeBudgetExceeded as exc:
                    manifest["status"] = "STORAGE_PAUSED"
                    manifest["storage_pause"] = {"date": manifest.get("active_date"), "pause_reason": str(exc),
                                                  "automatic_deletion": False, "timestamp_utc": _now(),
                                                  "resume_command": "resume-batch with the same --output-root"}
                    manifest["storage_summary"] = _campaign_storage_metrics(root, manifest)
                    _write_manifest(root, manifest)
                    return manifest
        manifest["active_process"] = single.process_identity()
        _write_manifest(root, manifest)
        try:
            return _execute_next(root, manifest)
        finally:
            manifest["active_process"] = None
            _write_manifest(root, manifest)


def run_batch(start_date: str | None, end_date: str | None, output_root: Path, *, campaign_manifest: Path | None = None) -> dict[str, Any]:
    root = single.ensure_owned_root(output_root, must_not_exist=True)
    campaign = None
    if campaign_manifest is not None:
        plan_path = Path(campaign_manifest).resolve()
        campaign, campaign_dates = _load_campaign_plan(plan_path)
        if campaign.get("standard_ready_scope_launchable") is not True:
            unresolved = campaign.get("unresolved_source_dates", [])
            unsupported = campaign.get("unsupported_source_dates", [])
            raise BatchError("STANDARD_READY_CAMPAIGN_SCOPE_INVALID:" + json.dumps({"unresolved": unresolved, "unsupported": unsupported}, sort_keys=True)[:3000])
        start_date = campaign["campaign_start_date"]
        end_date = campaign["campaign_end_date"]
        calendar_hash = campaign["source_calendar_sha256"]
        rows = [{
            "date": item["date"], "calendar_status": item["calendar_status"],
            "source_manifest": item["source_manifest"],
            "source_manifest_sha256": item["source_manifest_sha256"],
            "source_payload_identity": item["source_payload_identity"],
            "status": "PENDING", "stage_statuses": {str(stage): "PENDING" for stage in range(2, 14)},
            "output_root": None, "outputs": [], "failure": None,
        } for item in campaign_dates]
    else:
        if not start_date or not end_date:
            raise BatchError("DATE_RANGE_OR_CAMPAIGN_MANIFEST_REQUIRED")
        calendar_hash, rows = _date_rows(start_date, end_date)
    with _controller_lock():
        volume_state = None
        if campaign is not None and campaign.get("schema") == CAMPAIGN_SCHEMA_ZSTD_V110:
            volume_state = volume_budget.capture(root.parent)
        root.mkdir(parents=True, exist_ok=False)
        manifest: dict[str, Any] = {
            "schema": SCHEMA,
            "batch_id": campaign.get("campaign_id") if campaign else "historical_batch_" + start_date + "_through_" + end_date,
            "batch_root": str(root.resolve()),
            "start_date": start_date,
            "end_date": end_date,
            "source_calendar_path": str(single.SOURCE_INDEX.resolve()),
            "source_calendar_sha256": calendar_hash,
            "dates": rows,
            "status": "PENDING",
            "active_date": None,
            "active_process": None,
            "last_completed_date": None,
            "last_capacity_admission": None,
            "failure": None,
            "recovery_history": [],
            "created_utc": _now(),
            "updated_utc": _now(),
        }
        if campaign is not None:
            plan_path = Path(campaign_manifest).resolve()
            compression_policy = campaign.get("storage_profile", {}).get("compression_policy", "NONE")
            manifest.update({
                "campaign_plan": {"path": str(plan_path), "physical_sha256": _sha256(plan_path),
                                  "schema": campaign.get("schema"),
                                  "canonical_sha256": campaign["campaign_manifest_canonical_sha256"]},
                "compression_policy": compression_policy,
                "maximum_archive_bytes_per_date": campaign.get("storage_profile", {}).get("maximum_archive_bytes_per_date", 20 * 1024**3),
                "remove_raw_after_archive": campaign.get("storage_profile", {}).get("raw_removal_after_archive", False),
                "volume_budget": volume_state,
                "accepted_prefix_date_count": campaign["accepted_prefix_date_count"],
                "isolated_verified_date_count": len(campaign["isolated_verified_runs"]),
                "pre_start_ready_date_count": campaign["classification_counts"].get("PRE_START_READY_SOURCE_DATES_OUT_OF_SCOPE", 0),
                "source_date_count": campaign["source_calendar_date_count"],
                "conservative_per_date_budget_bytes": campaign["storage_profile"]["conservative_per_date_budget_bytes"],
                "conservative_retained_per_date_budget_bytes": campaign["storage_profile"].get(
                    "conservative_retained_per_date_budget_bytes",
                    campaign["storage_profile"]["conservative_per_date_budget_bytes"]),
                "campaign_date_count": campaign["campaign_date_count"],
                "blocked_source_date_count": campaign["unresolved_source_date_count"],
                "unresolved_source_dates": campaign["unresolved_source_dates"],
                "overall_source_calendar_complete": campaign["overall_source_calendar_complete"],
            })
            manifest["storage_summary"] = _campaign_storage_metrics(root, manifest)
        _write_manifest(root, manifest)
        manifest["active_process"] = single.process_identity()
        _write_manifest(root, manifest)
        try:
            return _execute_next(root, manifest)
        finally:
            manifest["active_process"] = None
            _write_manifest(root, manifest)


def resume_batch(output_root: Path) -> dict[str, Any]:
    return _acquire_and_execute(output_root, resume_existing=True)


def batch_status(output_root: Path) -> dict[str, Any]:
    root = single.ensure_owned_root(output_root)
    manifest = _read_manifest(root)
    live = bool(manifest.get("active_process") and single.process_is_same(manifest["active_process"]))
    dates = []
    for row in manifest["dates"]:
        current_status = row["status"]
        current_stages = row.get("stage_statuses", {})
        current_outputs = row.get("stage_outputs", [])
        run_root = root / f"run_{row['date']}"
        if run_root.is_dir() and (run_root / "workflow_ledger_v100.json").is_file():
            _date_snapshot(run_root, row["date"], row["source_manifest_sha256"])
            ledger = single._read_ledger(run_root)
            current_status = ledger.get("status", "UNKNOWN")
            current_stages = {str(stage): value.get("status", "UNKNOWN") for stage, value in ledger["stages"].items()}
            current_outputs = [{"stage": int(stage), "status": value.get("status", "UNKNOWN"), "outputs": value.get("outputs", [])} for stage, value in sorted(ledger["stages"].items(), key=lambda pair: int(pair[0]))]
        dates.append({"date": row["date"], "status": current_status, "completed_stages": sum(value == "COMPLETE_VERIFIED" for value in current_stages.values()), "stage_statuses": current_stages, "stage_outputs": current_outputs, "output_root": row.get("output_root"), "failure": row.get("failure")})
    result = {"schema": SCHEMA + "_status", "batch_id": manifest["batch_id"], "batch_root": str(root.resolve()), "status": manifest["status"], "active_date": manifest.get("active_date"), "owner_process_alive": live, "dates": dates, "last_completed_date": manifest.get("last_completed_date"), "batch_manifest_sha256": manifest["batch_manifest_sha256"], "historical_payload_status": "UNRECOVERED / UNVERIFIED", "canonical_acceptance": False, "overall_source_calendar_complete": manifest.get("overall_source_calendar_complete", True)}
    if manifest.get("campaign_plan"):
        result["campaign_summary"] = _campaign_storage_metrics(root, manifest)
        result["campaign_plan"] = manifest["campaign_plan"]
        result["storage_pause"] = manifest.get("storage_pause")
        result["blocked_source_dates"] = manifest.get("unresolved_source_dates", [])
        result["date_status_counts"] = {
            status: sum(item["status"] == status for item in dates)
            for status in sorted({item["status"] for item in dates})
        }
    return result


def batch_cleanup_report(output_root: Path) -> dict[str, Any]:
    root = single.ensure_owned_root(output_root)
    manifest = _read_manifest(root)
    if manifest.get("active_process") and single.process_is_same(manifest["active_process"]):
        raise BatchError("BATCH_CLEANUP_REQUIRES_BATCH_STOPPED")
    report_path = root / "batch_cleanup_report_v100.json"
    rows = []
    for path in sorted(item for item in root.rglob("*") if item.is_file() and item != report_path and not item.name.endswith(".pending") and ".pending." not in item.name):
        if path.name == "workflow_ledger_v100.json":
            classification = "DATE_WORKFLOW_LEDGER"
        elif path.name == "batch_progress_v100.json":
            classification = "BATCH_PROGRESS_MANIFEST"
        elif path.name == "result_v100.json":
            classification = "DATE_RESULT"
        elif path.name == "operator.lock.json":
            classification = "RELEASED_DATE_LOCK_EVIDENCE"
        elif path.name == "cleanup_report_v100.json":
            classification = "DATE_CLEANUP_REPORT"
        elif path.name == "status_v100.json":
            classification = "DATE_STATUS_REPORT"
        elif "recovery_evidence" in path.parts:
            classification = "INTERRUPTION_OR_FAILURE_EVIDENCE"
        elif path.name == "zstd_retention_receipt_v101.json":
            classification = "ZSTD_RETENTION_RECEIPT_REQUIRED_FOR_COMPLETED_DATE_VERIFICATION"
        elif path.name == "zstd_retention_journal_v101.json":
            classification = "ZSTD_RETENTION_RECOVERY_JOURNAL"
        elif path.name == "raw_retirement_journal_v100.json":
            classification = "RAW_RETIREMENT_PER_FILE_RECOVERY_JOURNAL"
        elif path.name == "zstd_retention_v101.lock":
            classification = "ZSTD_RETENTION_SERIALIZATION_LOCK_EVIDENCE"
        elif "storage_archives_v101" in path.parts:
            classification = "ZSTD_ARCHIVE_REQUIRED_FOR_COMPLETED_DATE_VERIFICATION"
        elif path.name.endswith(".jsonl") or ".COMPLETE.json" in path.name:
            classification = "STAGE_OUTPUT_OR_CHECKPOINT"
        else:
            classification = "OTHER_RETAINED_EVIDENCE_REQUIRES_OPERATOR_REVIEW"
        referenced = (path.name in {"workflow_ledger_v100.json", "zstd_retention_receipt_v101.json", "zstd_retention_journal_v101.json", "zstd_retention_v101.lock"} or
                      classification in {"STAGE_OUTPUT_OR_CHECKPOINT", "ZSTD_ARCHIVE_REQUIRED_FOR_COMPLETED_DATE_VERIFICATION"})
        temporary = any(token in path.name.lower() for token in ("temp", "scratch", ".tmp", ".pending"))
        eligibility = (
            "NOT_ELIGIBLE_WHILE_CAMPAIGN_RESUMABLE" if referenced else
            "POTENTIALLY_ELIGIBLE_ONLY_AFTER_FINAL_REFERENCE_VERIFICATION" if temporary else
            "REVIEW_ONLY_AFTER_FINAL_REFERENCE_RECONCILIATION"
        )
        rows.append({"relative_path": path.relative_to(root).as_posix(), "path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": _sha256(path), "classification": classification, "cleanup_eligibility": eligibility, "disposition": "RETAIN; no automatic deletion"})
    external = []
    if manifest.get("campaign_plan"):
        plan_path = Path(manifest["campaign_plan"]["path"])
        external.append({"path": str(plan_path), "sha256": _sha256(plan_path), "classification": "FROZEN_CAMPAIGN_PLAN", "disposition": "RETAIN"})
        plan, _rows = _load_campaign_plan(
            plan_path, transition_root=root, transition_manifest=manifest,
        )
        prefix_path = Path(plan["accepted_prefix_reference_path"])
        external.extend(plan["artifact_inventory"])
    report = {"schema": SCHEMA + "_cleanup_report", "batch_id": manifest["batch_id"], "generated_utc": _now(), "scope": "read-only batch artifact inventory", "files": rows, "files_inventoried": len(rows), "total_bytes_inventoried": sum(row["bytes"] for row in rows), "external_evidence_inventory": external, "external_evidence_count": len(external), "unclassified_count": sum(row["classification"].startswith("OTHER_") for row in rows), "automatic_deletion_performed": False}
    report["canonical_sha256"] = _canonical_sha(report)
    _atomic_json(report_path, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Resumable sequential historical Stage 02-13 batch controller",
        epilog="Campaign storage admission is governed by the 75 GiB minimum C: free-space floor and conservative operation reservations; cumulative campaign growth is reported, not capped.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare-full-campaign")
    prepare.add_argument("--output-path", required=True)
    prepare.add_argument("--accepted-prefix-reference", required=True)
    prepare.add_argument("--isolated-run", action="append", required=True, help="DATE=RUN_ROOT; provide all seven previously verified runs")
    prepare.add_argument("--compress-completed-jsonl", action="store_true",
                         help="Opt in to NTFS compression of ledger-listed JSONL only after COMPLETE_VERIFIED")
    prepare.add_argument("--archive-completed-jsonl-zstd", action="store_true",
                         help="Opt in to original Zstandard level-3 archives after COMPLETE_VERIFIED")
    prepare.add_argument("--maximum-archive-bytes-per-date", type=int, default=20 * 1024**3,
                         help="Per-date archive codec safety limit for ledger-listed raw JSONL bytes; not a campaign disk budget")
    prepare.add_argument("--remove-raw-after-archive", action="store_true",
                         help="Explicitly opt in to raw JSONL removal after verified archive receipt publication")
    run = sub.add_parser("run-batch")
    run.add_argument("--start-date")
    run.add_argument("--end-date")
    run.add_argument("--campaign-manifest")
    run.add_argument("--output-root", required=True)
    transition = sub.add_parser("bind-runtime-transition")
    transition.add_argument("--output-root", required=True)
    transition.add_argument("--expected-predecessor-controller-sha256", required=True)
    transition_v101 = sub.add_parser("bind-runtime-transition-v101")
    transition_v101.add_argument("--output-root", required=True)
    transition_v102 = sub.add_parser("bind-runtime-transition-v102")
    transition_v102.add_argument("--output-root", required=True)
    transition_v103 = sub.add_parser("bind-runtime-transition-v103")
    transition_v103.add_argument("--output-root", required=True)
    transition_v104 = sub.add_parser("bind-runtime-transition-v104")
    transition_v104.add_argument("--output-root", required=True)
    transition_v105 = sub.add_parser("bind-runtime-transition-v105")
    transition_v105.add_argument("--output-root", required=True)
    transition_v106 = sub.add_parser("bind-runtime-transition-v106")
    transition_v106.add_argument("--output-root", required=True)
    transition_v107 = sub.add_parser("bind-runtime-transition-v107")
    transition_v107.add_argument("--output-root", required=True)
    for name in ("resume-batch", "batch-status", "batch-cleanup-report"):
        command = sub.add_parser(name)
        command.add_argument("--output-root", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare-full-campaign":
            roots: dict[str, Path] = {}
            for pair in args.isolated_run:
                if "=" not in pair:
                    raise BatchError("ISOLATED_RUN_ARGUMENT_MUST_BE_DATE_EQUALS_PATH")
                date_value, root = pair.split("=", 1)
                if date_value in roots:
                    raise BatchError("DUPLICATE_ISOLATED_RUN_DATE:" + date_value)
                roots[date_value] = Path(root)
            result = prepare_full_inventory_campaign_manifest(
                Path(args.output_path), accepted_prefix_reference_path=Path(args.accepted_prefix_reference),
                isolated_run_roots=roots, compress_completed_jsonl=args.compress_completed_jsonl,
                archive_completed_jsonl_zstd=args.archive_completed_jsonl_zstd,
                maximum_archive_bytes_per_date=args.maximum_archive_bytes_per_date,
                remove_raw_after_archive=args.remove_raw_after_archive,
            )
        elif args.command == "run-batch":
            result = run_batch(args.start_date, args.end_date, Path(args.output_root),
                               campaign_manifest=Path(args.campaign_manifest) if args.campaign_manifest else None)
        elif args.command == "bind-runtime-transition":
            result = prepare_runtime_transition(
                Path(args.output_root),
                expected_predecessor_sha256=args.expected_predecessor_controller_sha256,
            )
        elif args.command == "bind-runtime-transition-v101":
            result = prepare_runtime_transition_v101(Path(args.output_root))
        elif args.command == "bind-runtime-transition-v102":
            result = prepare_runtime_transition_v102(Path(args.output_root))
        elif args.command == "bind-runtime-transition-v103":
            result = prepare_runtime_transition_v103(Path(args.output_root))
        elif args.command == "bind-runtime-transition-v104":
            result = prepare_runtime_transition_v104(Path(args.output_root))
        elif args.command == "bind-runtime-transition-v105":
            result = prepare_runtime_transition_v105(Path(args.output_root))
        elif args.command == "bind-runtime-transition-v106":
            result = prepare_runtime_transition_v106(Path(args.output_root))
        elif args.command == "bind-runtime-transition-v107":
            result = prepare_runtime_transition_v107(Path(args.output_root))
        elif args.command == "resume-batch":
            result = resume_batch(Path(args.output_root))
        elif args.command == "batch-status":
            result = batch_status(Path(args.output_root))
        else:
            result = batch_cleanup_report(Path(args.output_root))
        if args.command == "prepare-full-campaign":
            output_path = Path(args.output_path).resolve()
            printed = {
                "decision": "STANDARD_READY_FULL_CAMPAIGN_LAUNCHABLE" if result["standard_ready_scope_launchable"] else "BLOCKED",
                "full_inventory_ready": result["full_inventory_ready"],
                "standard_ready_scope_launchable": result["standard_ready_scope_launchable"],
                "overall_source_calendar_complete": result["overall_source_calendar_complete"],
                "unresolved_source_date_count": result["unresolved_source_date_count"],
                "unresolved_source_dates": [{"date": item["date"], "blockers": item["blockers"],
                                             "expected_manifest_sha256": item["calendar_expected_manifest_sha256"],
                                             "actual_manifest_sha256": item["current_manifest_physical_sha256"],
                                             "manifest_status": item["manifest_status"]}
                                            for item in result["unresolved_source_dates"]],
                "manifest_path": str(output_path), "manifest_physical_sha256": _sha256(output_path),
                "manifest_canonical_sha256": result["campaign_manifest_canonical_sha256"],
                "campaign_start_date": result["campaign_start_date"], "campaign_end_date": result["campaign_end_date"],
                "campaign_date_count": result["campaign_date_count"],
                "compression_policy": result["storage_profile"].get("compression_policy", "NONE"),
                "source_calendar_date_count": result["source_calendar_date_count"],
                "classification_counts": result["classification_counts"],
                "source_calendar_absent_date_count_within_campaign": result["source_calendar_absent_date_count_within_campaign"],
                "source_calendar_absent_date_ranges_within_campaign": len(result["source_calendar_absent_date_ranges_within_campaign"]),
                "source_calendar_sha256": result["source_calendar_sha256"],
                "execution_shared_source_identity_canonical_sha256": result["execution_shared_source_identity_canonical_sha256"],
                "estimated_campaign_storage_bytes": result["storage_profile"]["estimated_campaign_storage_bytes"],
                "observed_mean_campaign_storage_estimate_bytes": result["storage_profile"]["observed_mean_campaign_storage_estimate_bytes"],
                "automatic_deletion": False,
            }
        elif args.command in {"run-batch", "resume-batch"}:
            printed = {
                "decision": result["status"], "batch_id": result["batch_id"],
                "batch_root": result["batch_root"], "batch_manifest_sha256": result["batch_manifest_sha256"],
                "active_date": result.get("active_date"), "last_completed_date": result.get("last_completed_date"),
                "campaign_date_count": result.get("campaign_date_count", len(result["dates"])),
                "completed_dates": sum(row.get("status") == "COMPLETE_VERIFIED" for row in result["dates"]),
                "remaining_dates": sum(row.get("status") != "COMPLETE_VERIFIED" for row in result["dates"]),
                "blocked_source_dates": result.get("blocked_source_date_count", 0),
                "storage_summary": result.get("storage_summary"), "storage_pause": result.get("storage_pause"),
                "historical_payload_status": "UNRECOVERED / UNVERIFIED", "canonical_acceptance": False,
            }
        elif args.command == "batch-status":
            printed = {key: value for key, value in result.items() if key != "dates"}
            printed["date_detail_count"] = len(result.get("dates", []))
        elif args.command == "batch-cleanup-report":
            printed = {key: value for key, value in result.items() if key not in {"files", "external_evidence_inventory"}}
            printed["external_evidence_count"] = result.get("external_evidence_count", 0)
        elif args.command == "bind-runtime-transition":
            printed = {
                "decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_BOUND",
                "schema": result["schema"],
                "campaign_id": result["campaign_id"],
                "activation_date": result["activation_date"],
                "completed_prefix_count": result["completed_prefix_count"],
                "predecessor_controller_sha256": result["predecessor_controller_sha256"],
                "successor_controller_sha256": result["successor_controller_sha256"],
                "transition_path": str(Path(args.output_root).resolve() / RUNTIME_TRANSITION_FILENAME),
                "transition_canonical_sha256": result["canonical_sha256"],
                "campaign_processing_started": False,
            }
        elif args.command == "bind-runtime-transition-v103":
            printed = {
                "decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_BOUND",
                "schema": result["schema"],
                "campaign_id": result["campaign_id"],
                "activation_date": result["activation_date"],
                "completed_prefix_count": result["completed_prefix_count"],
                "successor_controller_sha256": result["successor_controller_sha256"],
                "successor_single_date_controller_sha256": result["successor_single_date_controller_sha256"],
                "transition_path": str(Path(args.output_root).resolve() / RUNTIME_TRANSITION_V103_FILENAME),
                "transition_canonical_sha256": result["canonical_sha256"],
                "campaign_processing_started": False,
            }
        elif args.command == "bind-runtime-transition-v104":
            printed = {
                "decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_BOUND",
                "schema": result["schema"],
                "campaign_id": result["campaign_id"],
                "activation_date": result["activation_date"],
                "completed_prefix_count": result["completed_prefix_count"],
                "successor_controller_sha256": result["successor_controller_sha256"],
                "successor_guarded_writer_sha256": result["successor_guarded_writer_sha256"],
                "transition_path": str(Path(args.output_root).resolve() / RUNTIME_TRANSITION_V104_FILENAME),
                "transition_canonical_sha256": result["canonical_sha256"],
                "campaign_processing_started": False,
            }
        elif args.command == "bind-runtime-transition-v105":
            printed = {
                "decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_BOUND",
                "schema": result["schema"],
                "campaign_id": result["campaign_id"],
                "activation_date": result["activation_date"],
                "completed_prefix_count": result["completed_prefix_count"],
                "successor_controller_sha256": result["successor_controller_sha256"],
                "transition_path": str(Path(args.output_root).resolve() / RUNTIME_TRANSITION_V105_FILENAME),
                "transition_canonical_sha256": result["canonical_sha256"],
                "campaign_processing_started": False,
            }
        elif args.command == "bind-runtime-transition-v106":
            printed = {
                "decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_BOUND",
                "schema": result["schema"],
                "campaign_id": result["campaign_id"],
                "activation_date": result["activation_date"],
                "completed_prefix_count": result["completed_prefix_count"],
                "successor_controller_sha256": result["successor_controller_sha256"],
                "superseded_transition_physical_sha256": result["superseded_transition_physical_sha256"],
                "transition_path": str(Path(args.output_root).resolve() / RUNTIME_TRANSITION_V106_FILENAME),
                "transition_canonical_sha256": result["canonical_sha256"],
                "campaign_processing_started": False,
            }
        elif args.command == "bind-runtime-transition-v107":
            printed = {
                "decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_BOUND",
                "schema": result["schema"],
                "campaign_id": result["campaign_id"],
                "activation_date": result["activation_date"],
                "completed_prefix_count": result["completed_prefix_count"],
                "successor_controller_sha256": result["successor_controller_sha256"],
                "parent_transition_physical_sha256": result["parent_transition_physical_sha256"],
                "transition_path": str(Path(args.output_root).resolve() / RUNTIME_TRANSITION_V107_FILENAME),
                "transition_canonical_sha256": result["canonical_sha256"],
                "campaign_processing_started": False,
            }
        else:
            printed = result
        print(json.dumps(printed, sort_keys=True))
        return 0
    except KeyboardInterrupt:
        print(json.dumps({"decision": "BATCH_INTERRUPTED_RESUME_REQUIRED", "is_ready": False}), file=sys.stderr)
        return 130
    except Exception as exc:
        print(json.dumps({"decision": "BATCH_FAILED_CLOSED", "error_type": type(exc).__name__, "error": str(exc)[:2000]}, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
