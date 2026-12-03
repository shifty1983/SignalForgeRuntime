from __future__ import annotations

"""Append-only recovery adapter for descendant runtime identities in tail ledgers."""

import argparse
import json
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v111 as v111
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v112 as v112
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v113 as v113
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v114 as predecessor
from tools.workflow.historical_replay import signalforge_single_operator_history_v103 as history


SCHEMA = "signalforge_historical_batch_runtime_transition_v115"
FILENAME = "batch_runtime_transition_v115.json"
PARENT_FILENAME = predecessor.FILENAME
PARENT_PHYSICAL_SHA256 = "7532f2abc7cf4a12b83d6b4f16897cf51da32d8bfe58dcbe138171ad2cc9c11d"
PARENT_CANONICAL_SHA256 = "33504c2a503600929bbada575ae8bfef14f2776d38182a971cdd1d3ef1482456"
TAIL_DATES = ("2026-08-24", "2026-08-25", "2026-08-26")
FORBIDDEN_DATE = "2026-08-27"
PREFIX_COUNT = 785
PREFIX_LAST_DATE = "2026-08-21"
ROOT = Path(__file__).resolve().parents[3]
ADAPTER_PATH = Path(__file__).resolve()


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


def _manifest_row(manifest: dict[str, Any], date_value: str) -> dict[str, Any]:
    rows = manifest.get("dates")
    if not isinstance(rows, list) or len(rows) != 788:
        raise batch.BatchError("V115_CAMPAIGN_SCOPE_INVALID")
    found = [row for row in rows if row.get("date") == date_value]
    if len(found) != 1:
        raise batch.BatchError("V115_CAMPAIGN_DATE_INVALID:" + date_value)
    return found[0]


def _validate_failed_date_ledger(ledger: dict[str, Any], root: Path, v112_record: dict[str, Any]) -> dict[str, Any]:
    """Validate immutable date/source identity while allowing valid recovery metadata to advance."""
    if not isinstance(ledger, dict):
        raise batch.BatchError("V115_FAILED_DATE_LEDGER_INVALID")
    unsigned = dict(ledger)
    supplied = unsigned.pop("ledger_sha256", None)
    if not isinstance(supplied, str) or supplied != history.canonical_sha(unsigned):
        raise batch.BatchError("V115_FAILED_DATE_LEDGER_DIGEST_INVALID")
    expected = next((row for row in v112_record.get("tail_date_bindings", [])
                     if row.get("date") == TAIL_DATES[0]), None)
    if not isinstance(expected, dict):
        raise batch.BatchError("V115_V112_FAILED_DATE_BINDING_MISSING")
    manifest_path, payload, physical = history._date_manifest(TAIL_DATES[0])
    payload_identity = history.canonical_sha(payload)
    expected_identity = expected.get("successor_source_identity")
    actual_identity = ledger.get("source_identity")
    expected_last = expected.get("manifest_payload_identity")
    if (ledger.get("decision_date") != TAIL_DATES[0] or
            ledger.get("run_root") != str((root / "run_2026-08-24").resolve()) or
            ledger.get("engine_root") != str((root / "run_2026-08-24" / "engine").resolve()) or
            ledger.get("source_manifest") != str(manifest_path.resolve()) or
            ledger.get("source_manifest_sha256") != physical or
            ledger.get("manifest_payload_identity") != payload_identity or
            expected.get("manifest_path") != str(manifest_path.resolve()) or
            expected.get("manifest_sha256") != physical or
            expected_last != payload_identity or
            actual_identity != expected_identity or
            ledger.get("status") not in {"FAILED", "RUNNING", "INTERRUPTED", "COMPLETE_VERIFIED"}):
        raise batch.BatchError("V115_FAILED_DATE_IMMUTABLE_IDENTITY_INVALID")
    # Independently resolve the installed runtime against the source identity
    # accepted by v112. This rejects an altered source map even if its digest is
    # internally recomputed.
    resolved_identity = v112.successor_single._source_identity(manifest_path, physical)
    if resolved_identity != expected_identity:
        raise batch.BatchError("V115_FAILED_DATE_CURRENT_SOURCE_BINDING_INVALID")
    return expected_identity


@contextmanager
def _legacy_failed_identity_compatibility(root: Path, v112_record: dict[str, Any]) -> Iterator[None]:
    """Keep v111's immutable verifier intact while adapting only its stale identity equality.

    v111 is hash-pinned by v112. Its final failed-ledger check only recognizes
    the two identities that existed when v111 was created. Validate the live
    ledger against the v112 successor identity first, then expose the original
    v111 successor projection only to that legacy check. All v111 source,
    prefix, manifest, and transition comparisons continue to execute unchanged.
    """
    original_tail_bindings = v111._tail_bindings
    original_read_ledger = v111.successor_single._read_ledger
    v111_record = _read_canonical(root / v111.FILENAME, "V115_V111")
    v111_expected = next((row.get("successor_source_identity")
                          for row in v111_record.get("tail_date_bindings", [])
                          if row.get("date") == TAIL_DATES[0]), None)
    if not isinstance(v111_expected, dict):
        raise batch.BatchError("V115_V111_FAILED_DATE_BINDING_MISSING")

    def compatibility_tail_bindings(legacy_root: Path, manifest: dict[str, Any],
                                    parent: dict[str, Any], *, initial: bool = False):
        def verified_ledger_read(path: Path):
            ledger = original_read_ledger(path)
            if Path(path).resolve() == (root / "run_2026-08-24").resolve():
                _validate_failed_date_ledger(ledger, root, v112_record)
                projected = dict(ledger)
                projected["source_identity"] = v111_expected
                return projected
            return ledger

        v111.successor_single._read_ledger = verified_ledger_read
        try:
            return original_tail_bindings(legacy_root, manifest, parent, initial=initial)
        finally:
            v111.successor_single._read_ledger = original_read_ledger

    v111._tail_bindings = compatibility_tail_bindings
    try:
        yield
    finally:
        v111._tail_bindings = original_tail_bindings
        v111.successor_single._read_ledger = original_read_ledger


def _load_verified_chain(root: Path, *, verify_prefix: bool = True):
    root = Path(root).resolve()
    manifest, plan, v114_record = predecessor._load_and_verify(root)
    v112_record = _read_canonical(root / v112.FILENAME, "V115_V112")
    if (_sha(root / v112.FILENAME) != predecessor.V112_PHYSICAL_SHA256 or
            v112_record.get("canonical_sha256") != predecessor.V112_CANONICAL_SHA256 or
            v112_record.get("schema") != v112.SCHEMA or
            v112_record.get("parent_transition_physical_sha256") != v112.PARENT_PHYSICAL_SHA256 or
            v112_record.get("parent_transition_canonical_sha256") != v112.PARENT_CANONICAL_SHA256):
        raise batch.BatchError("V115_V112_CHAIN_INVALID")
    with _legacy_failed_identity_compatibility(root, v112_record):
        plan_v112, rows = v112._load_plan(root, manifest)
        if plan_v112.get("campaign_manifest_canonical_sha256") != plan.get("campaign_manifest_canonical_sha256"):
            raise batch.BatchError("V115_CAMPAIGN_PLAN_BINDING_INVALID")
        verified_v112 = v112._verify(root, manifest, plan_v112, verify_prefix=verify_prefix)
        v113_record = _read_canonical(root / v113.FILENAME, "V115_V113")
        verified_v113 = v113._verify_record(root, plan_v112, verified_v112, v113_record)
    if verified_v112.get("canonical_sha256") != v112_record.get("canonical_sha256"):
        raise batch.BatchError("V115_V112_VERIFICATION_INVALID")
    return manifest, plan, verified_v112, verified_v113, v114_record


def _validate_campaign_state(manifest: dict[str, Any], *, initial: bool = False) -> None:
    rows = manifest.get("dates", [])
    if (len(rows) != 788 or [row.get("date") for row in rows[-3:]] != list(TAIL_DATES) or
            len({row.get("date") for row in rows}) != 788 or FORBIDDEN_DATE in {row.get("date") for row in rows}):
        raise batch.BatchError("V115_CAMPAIGN_SCOPE_INVALID")
    if any(row.get("status") != "COMPLETE_VERIFIED" for row in rows[:-3]):
        raise batch.BatchError("V115_COMPLETED_PREFIX_INVALID")
    tail = [row.get("status") for row in rows[-3:]]
    allowed = {"FAILED", "PENDING", "RUNNING", "INTERRUPTED", "COMPLETE_VERIFIED"}
    if any(state not in allowed for state in tail):
        raise batch.BatchError("V115_TAIL_STATUS_INVALID")
    done = sum(state == "COMPLETE_VERIFIED" for state in tail)
    expected_last = rows[-4]["date"] if done == 0 else rows[-3 + done - 1]["date"]
    if (sum(row.get("status") == "COMPLETE_VERIFIED" for row in rows) != PREFIX_COUNT + done or
            manifest.get("last_completed_date") != expected_last):
        raise batch.BatchError("V115_COMPLETED_PREFIX_OR_LAST_DATE_INVALID")
    if initial and tail != ["FAILED", "PENDING", "PENDING"]:
        raise batch.BatchError("V115_INITIAL_TAIL_STATE_INVALID")


def _record(root: Path, manifest: dict[str, Any], plan: dict[str, Any], v112_record: dict[str, Any],
            v113_record: dict[str, Any], v114_record: dict[str, Any]) -> dict[str, Any]:
    prefix = v114_record.get("completed_prefix_evidence_canonical_sha256")
    if (v114_record.get("completed_prefix_count") != PREFIX_COUNT or
            v114_record.get("completed_prefix_last_date") != PREFIX_LAST_DATE or
            prefix != v112_record.get("completed_prefix_evidence_canonical_sha256") or
            prefix != v113_record.get("completed_prefix_evidence_canonical_sha256")):
        raise batch.BatchError("V115_COMPLETED_PREFIX_BINDING_INVALID")
    return {
        "schema": SCHEMA,
        "campaign_id": plan.get("campaign_id"),
        "batch_root": str(root.resolve()),
        "campaign_plan_path": v114_record.get("campaign_plan_path"),
        "campaign_plan_physical_sha256": v114_record.get("campaign_plan_physical_sha256"),
        "campaign_plan_canonical_sha256": v114_record.get("campaign_plan_canonical_sha256"),
        "parent_transition_path": str((root / PARENT_FILENAME).resolve()),
        "parent_transition_physical_sha256": PARENT_PHYSICAL_SHA256,
        "parent_transition_canonical_sha256": PARENT_CANONICAL_SHA256,
        "completed_prefix_count": PREFIX_COUNT,
        "completed_prefix_last_date": PREFIX_LAST_DATE,
        "completed_prefix_evidence_canonical_sha256": prefix,
        "tail_dates": list(TAIL_DATES),
        "tail_source_bindings": v114_record.get("tail_source_bindings"),
        "v111_legacy_identity_projection": "VALIDATE_LIVE_LEDGER_AGAINST_V112_SUCCESSOR_BEFORE_SCOPED_V111_PROJECTION",
        "v112_failed_date_identity_sha256": _canonical(next(
            row["successor_source_identity"] for row in v112_record["tail_date_bindings"]
            if row.get("date") == TAIL_DATES[0])),
        "predecessor_adapter_path": str(Path(predecessor.__file__).resolve()),
        "predecessor_adapter_sha256": _sha(Path(predecessor.__file__).resolve()),
        "successor_adapter_path": str(ADAPTER_PATH),
        "successor_adapter_sha256": _sha(ADAPTER_PATH),
        "storage_floor_bytes": 75 * 1024**3,
        "processing_started": False,
        "created_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }


def _verify_record(root: Path, manifest: dict[str, Any], plan: dict[str, Any],
                   v112_record: dict[str, Any], v113_record: dict[str, Any],
                   v114_record: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
    expected = _record(root, manifest, plan, v112_record, v113_record, v114_record)
    checks = (
        value.get("schema") == SCHEMA,
        value.get("campaign_id") == plan.get("campaign_id"),
        Path(value.get("batch_root", "")).resolve() == root.resolve(),
        Path(value.get("campaign_plan_path", "")).resolve() == Path(expected["campaign_plan_path"]).resolve(),
        value.get("campaign_plan_physical_sha256") == expected["campaign_plan_physical_sha256"],
        value.get("campaign_plan_canonical_sha256") == expected["campaign_plan_canonical_sha256"],
        Path(value.get("parent_transition_path", "")).resolve() == (root / PARENT_FILENAME).resolve(),
        value.get("parent_transition_physical_sha256") == _sha(root / PARENT_FILENAME) == PARENT_PHYSICAL_SHA256,
        value.get("parent_transition_canonical_sha256") == v114_record.get("canonical_sha256") == PARENT_CANONICAL_SHA256,
        value.get("completed_prefix_count") == PREFIX_COUNT,
        value.get("completed_prefix_last_date") == PREFIX_LAST_DATE,
        value.get("completed_prefix_evidence_canonical_sha256") == expected["completed_prefix_evidence_canonical_sha256"],
        value.get("tail_dates") == list(TAIL_DATES),
        value.get("tail_source_bindings") == v114_record.get("tail_source_bindings"),
        value.get("v111_legacy_identity_projection") == expected["v111_legacy_identity_projection"],
        value.get("v112_failed_date_identity_sha256") == expected["v112_failed_date_identity_sha256"],
        Path(value.get("predecessor_adapter_path", "")).resolve() == Path(predecessor.__file__).resolve(),
        value.get("predecessor_adapter_sha256") == _sha(Path(predecessor.__file__).resolve()),
        Path(value.get("successor_adapter_path", "")).resolve() == ADAPTER_PATH,
        value.get("successor_adapter_sha256") == _sha(ADAPTER_PATH),
        value.get("storage_floor_bytes") == 75 * 1024**3,
        value.get("processing_started") is False,
    )
    if not all(checks):
        raise batch.BatchError("V115_BINDING_INVALID")
    _validate_campaign_state(manifest)
    # The ledger digest is always checked; the immutable source identity must
    # match the exact v112 successor. Mutable status/error/recovery fields are
    # intentionally outside the transition identity comparison.
    _validate_failed_date_ledger(history._read_ledger(root / "run_2026-08-24"), root, v112_record)
    return value


def _load_and_verify(root: Path, *, verify_prefix: bool = True):
    root = Path(root).resolve()
    manifest, plan, v112_record, v113_record, v114_record = _load_verified_chain(root, verify_prefix=verify_prefix)
    value = _read_canonical(root / FILENAME, "V115_TRANSITION")
    _verify_record(root, manifest, plan, v112_record, v113_record, v114_record, value)
    return manifest, plan, value


def _construct(root: Path) -> dict[str, Any]:
    root = history.ensure_owned_root(Path(root))
    with batch._controller_lock():
        manifest = batch._read_manifest(root)
        if manifest.get("active_process") and history.process_is_same(manifest["active_process"]):
            raise batch.BatchError("V115_REQUIRES_STOPPED_CAMPAIGN")
        _validate_campaign_state(manifest, initial=True)
        manifest, plan, v112_record, v113_record, v114_record = _load_verified_chain(root)
        target = root / FILENAME
        if target.exists() or target.is_symlink():
            raise batch.BatchError("V115_TRANSITION_TARGET_COLLISION")
        value = _record(root, manifest, plan, v112_record, v113_record, v114_record)
        value["canonical_sha256"] = _canonical(value)
        batch._atomic_json(target, value)
        return _load_and_verify(root)[2]


def _install_compatibility(root: Path, v112_record: dict[str, Any]):
    original_tail_bindings = v111._tail_bindings
    original_read_ledger = v111.successor_single._read_ledger
    v111_record = _read_canonical(root / v111.FILENAME, "V115_V111")
    legacy_identity = next(row.get("successor_source_identity") for row in v111_record.get("tail_date_bindings", [])
                           if row.get("date") == TAIL_DATES[0])

    def compatible_tail_bindings(legacy_root, legacy_manifest, legacy_parent, *, initial=False):
        def checked_read(path):
            ledger = original_read_ledger(path)
            if Path(path).resolve() == (root / "run_2026-08-24").resolve():
                _validate_failed_date_ledger(ledger, root, v112_record)
                ledger = dict(ledger)
                ledger["source_identity"] = legacy_identity
            return ledger
        v111.successor_single._read_ledger = checked_read
        try:
            return original_tail_bindings(legacy_root, legacy_manifest, legacy_parent, initial=initial)
        finally:
            v111.successor_single._read_ledger = original_read_ledger

    v111._tail_bindings = compatible_tail_bindings
    return original_tail_bindings, original_read_ledger


def _resume(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("resume-batch",))
    parser.add_argument("--output-root", required=True)
    args = parser.parse_args(argv)
    root = Path(args.output_root).resolve()
    manifest, plan, v112_record, v113_record, v114_record = _load_verified_chain(root)
    value = _read_canonical(root / FILENAME, "V115_TRANSITION")
    _verify_record(root, manifest, plan, v112_record, v113_record, v114_record, value)
    original_tail, original_read = _install_compatibility(root, v112_record)
    try:
        return predecessor._resume(argv)
    finally:
        v111._tail_bindings = original_tail
        v111.successor_single._read_ledger = original_read


def main(argv: list[str] | None = None) -> int:
    argsv = list(sys.argv[1:] if argv is None else argv)
    if not argsv:
        print("usage: bind-runtime-transition-v115 --output-root PATH | resume-batch --output-root PATH", file=sys.stderr)
        return 2
    if argsv[0] == "bind-runtime-transition-v115":
        parser = argparse.ArgumentParser()
        parser.add_argument("command")
        parser.add_argument("--output-root", required=True)
        args = parser.parse_args(argsv)
        value = _construct(Path(args.output_root))
        print(json.dumps({"decision": "V115_FAILED_DATE_IDENTITY_COMPATIBILITY_BOUND",
                          "schema": SCHEMA, "completed_prefix_count": value["completed_prefix_count"],
                          "adapter_sha256": value["successor_adapter_sha256"],
                          "canonical_sha256": value["canonical_sha256"],
                          "transition_path": str(Path(args.output_root).resolve() / FILENAME),
                          "processing_started": False}, sort_keys=True))
        return 0
    if argsv[0] == "resume-batch":
        return _resume(argsv)
    if argsv[0] in {"batch-status", "batch-cleanup-report"}:
        return predecessor.batch.main(argsv)
    print("unsupported command for v115 successor adapter", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
