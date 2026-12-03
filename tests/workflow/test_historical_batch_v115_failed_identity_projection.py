from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path.cwd() / "src"))
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v111 as v111
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v112 as v112
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v115 as v115
from tools.workflow.historical_replay import signalforge_single_operator_history_v103 as history


ROOT = Path(
    "artifacts/current_run/operator_historical_runs/"
    "standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
).resolve()


@pytest.fixture(scope="module")
def bindings():
    manifest, plan, v112_record, plan_path, v113_record = v115.predecessor._load_chain(ROOT)
    v114_record = v115._read_canonical(ROOT / v115.predecessor.FILENAME, "TEST_V114")
    v115.v113._verify_record(ROOT, plan, v112_record, v113_record)
    ledger = history._read_ledger(ROOT / "run_2026-08-24")
    expected = next(row["successor_source_identity"] for row in v112_record["tail_date_bindings"]
                    if row["date"] == "2026-08-24")
    return manifest, plan, v112_record, v113_record, v114_record, ledger, expected


def _reseal(ledger: dict) -> dict:
    result = dict(ledger)
    result.pop("ledger_sha256", None)
    result["ledger_sha256"] = history.canonical_sha(result)
    return result


def test_exact_stopped_chain_accepts_v112_descendant_identity(bindings):
    manifest, plan, v112_record, v113_record, v114_record, ledger, expected = bindings
    assert ledger["source_identity"] == expected
    assert v115._validate_failed_date_ledger(ledger, ROOT, v112_record) == expected
    assert v112_record["completed_prefix_count"] == 785
    assert v112_record["completed_prefix_evidence_canonical_sha256"] == (
        "b19a413366a539cf99354c2e34f7d7862e25ec8aed84d5239874aa6c1ab87152"
    )
    assert manifest["active_process"] is None
    assert len(manifest["dates"]) == 788


def test_valid_failure_and_recovery_metadata_can_advance_without_identity_drift(bindings):
    _, _, v112_record, _, _, ledger, expected = bindings
    changed = copy.deepcopy(ledger)
    changed["status"] = "INTERRUPTED"
    changed["updated_utc"] = "2026-11-24T00:00:00Z"
    changed["error"] = {"type": "Interrupted", "message": "operator stop"}
    changed.setdefault("recovery_actions", []).append(
        {"action": "TEST_ONLY_RECOVERY_METADATA_ADVANCE", "timestamp_utc": "2026-11-24T00:00:00Z"}
    )
    assert v115._validate_failed_date_ledger(_reseal(changed), ROOT, v112_record) == expected


@pytest.mark.parametrize("source_key", ["controller", "stage_02_HISTORICAL_OPTION_CHAIN", "date_source_manifest"])
def test_changed_source_identity_is_rejected_even_with_resealed_ledger(bindings, source_key):
    _, _, v112_record, _, _, ledger, _ = bindings
    changed = copy.deepcopy(ledger)
    changed["source_identity"]["sources"][source_key] = "0" * 64
    changed["source_identity"]["fingerprint"] = "1" * 64
    with pytest.raises(batch.BatchError, match="V115_FAILED_DATE_IMMUTABLE_IDENTITY_INVALID"):
        v115._validate_failed_date_ledger(_reseal(changed), ROOT, v112_record)


def test_corrupted_ledger_digest_is_rejected(bindings):
    _, _, v112_record, _, _, ledger, _ = bindings
    changed = copy.deepcopy(ledger)
    changed["error"] = {"type": "Corrupted", "message": "digest not updated"}
    with pytest.raises(batch.BatchError, match="V115_FAILED_DATE_LEDGER_DIGEST_INVALID"):
        v115._validate_failed_date_ledger(changed, ROOT, v112_record)


def test_changed_date_manifest_binding_is_rejected(bindings):
    _, _, v112_record, _, _, ledger, _ = bindings
    changed = copy.deepcopy(ledger)
    changed["source_manifest_sha256"] = "2" * 64
    with pytest.raises(batch.BatchError, match="V115_FAILED_DATE_IMMUTABLE_IDENTITY_INVALID"):
        v115._validate_failed_date_ledger(_reseal(changed), ROOT, v112_record)


def test_tampered_transition_prefix_is_rejected(bindings):
    manifest, plan, v112_record, v113_record, v114_record, _, _ = bindings
    changed = copy.deepcopy(v112_record)
    changed["completed_prefix_evidence_canonical_sha256"] = "3" * 64
    with pytest.raises(batch.BatchError, match="V115_COMPLETED_PREFIX_BINDING_INVALID"):
        v115._record(ROOT, manifest, plan, changed, v113_record, v114_record)


def test_original_v111_transition_bytes_and_projection_remain_unchanged(bindings):
    original_path = ROOT / v111.FILENAME
    transition = v115._read_canonical(original_path, "TEST_V111")
    assert v115._sha(original_path) == v112.PARENT_PHYSICAL_SHA256
    assert transition["canonical_sha256"] == v112.PARENT_CANONICAL_SHA256
    expected = next(row["successor_source_identity"] for row in transition["tail_date_bindings"]
                    if row["date"] == "2026-08-24")
    _, _, v112_record, _, _, ledger, current = bindings
    assert expected["sources"]["controller"] == "b35128f7defe1a237d37ba6a761d446b2d7707dcf4de97894903de603fa393f2"
    assert current["sources"]["controller"] == "42b13b8e2bd701acfc787d2e275002ae4fa98046f33aff1fc015b804af6b2a1c"
    assert ledger["source_identity"] == current


def test_v111_resume_compatibility_is_scoped_and_returns_original_binding_projection(bindings):
    manifest, plan, v112_record, _, _, _, _ = bindings
    parent = v111._parent(ROOT, plan, manifest)
    expected = v115._read_canonical(ROOT / v111.FILENAME, "TEST_V111")
    original_tail = v111._tail_bindings
    original_reader = v111.successor_single._read_ledger
    installed_tail, installed_reader = v115._install_compatibility(ROOT, v112_record)
    try:
        projected = v111._tail_bindings(ROOT, manifest, parent)
        assert projected == expected["tail_date_bindings"]
        assert v111._tail_bindings is not original_tail
    finally:
        v111._tail_bindings = installed_tail
        v111.successor_single._read_ledger = installed_reader
    assert v111._tail_bindings is original_tail
    assert v111.successor_single._read_ledger is original_reader
