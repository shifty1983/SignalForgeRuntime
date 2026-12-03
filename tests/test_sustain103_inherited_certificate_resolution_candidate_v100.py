from __future__ import annotations

import json
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tools.workflow.historical_replay import (
    capacity_capped_production_recovery_batch_v100 as recovery_controller,
)
from tools.workflow.historical_replay import (
    production_configuration_qualification_v100 as production_qualification,
)
from tools.workflow.historical_replay import (
    production_storage_governed_recovery_lifecycle_v100 as old_lifecycle,
)
from tools.workflow.historical_replay import (
    storage_governed_recovery_lifecycle_v100 as frozen_storage,
)
from tools.workflow.historical_replay import (
    sustain103_forecast_binding_qualification_adapter_v100 as certificate_adapter,
)
from tools.workflow.historical_replay import (
    sustain103_inherited_certificate_resolution_candidate_v100 as candidate,
)
from tools.workflow.historical_replay import (
    sustain103_successor_runtime_release_resolver_v108 as accepted_v108,
)


REGISTRY = ROOT / "workflow/governance/decision_registry_v100"
DATE_INHERITED = "2022-07-22"
DATE_SUCCESSOR = "2023-06-27"


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _frozen_row(date: str):
    for line in (frozen_storage.DESIGN / "frozen_reconstruction_call_inputs_v100.jsonl").read_text(
        encoding="utf-8-sig"
    ).splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("decision_date") == date:
                return row
    raise AssertionError(f"frozen date missing: {date}")


def _bind():
    mapping = accepted_v108.effective_source_map(
        registry_root=REGISTRY, repo=ROOT, source_root=ROOT
    )
    candidate.clear_audit()
    candidate.bind_qualification_context(
        mapping, registry_root=REGISTRY, repo=ROOT, source_root=ROOT,
        batch_id="sustain103-june27-canary", max_dates=1,
    )


class _ReadOnlyGovernance:
    """Expose snapshot/policy only; all other governance methods are denied."""

    def __init__(self, governance):
        self.__governance = governance
        self.fixture_mode = governance.fixture_mode
        self.policy = governance.policy

    def snapshot(self):
        return self.__governance.snapshot()

    def __getattr__(self, name):
        raise AssertionError(f"write or unsupported governance method denied: {name}")


def _snapshot_sha(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def test_july_22_filters_incomplete_legacy_candidate_and_keeps_two_exact_certificates():
    _bind()
    expected = production_qualification.frozen_payloads(_frozen_row(DATE_INHERITED))

    observed = candidate.qualification(DATE_INHERITED)

    assert observed == expected
    audit = candidate.audit_snapshot()[-1]
    assert audit["target_date"] == DATE_INHERITED
    assert audit["coarse_candidates_examined"] == 4
    assert audit["incomplete_candidates_excluded"] == [{
        "decision_date": "2022-06-27",
        "missing_identity_fields": ["forecast_binding", "forecast_explicit_reuse_marker"],
    }]
    assert audit["full_identity_match_dates"] == ["2021-08-13", "2025-08-15"]
    assert audit["deterministic_match_dates"] == ["2021-08-13", "2025-08-15"]
    assert audit["complete_identity_nonmatches"] == ["2025-08-19"]
    assert audit["result_payload_count"] == 10


def test_shared_filter_does_not_drop_complete_identity_mismatch_or_fill_fields():
    target = _frozen_row(DATE_INHERITED)
    selections = _read(old_lifecycle.QUALIFICATION / "canary_selection_and_bound_inputs_v102.json")
    filtered, omitted = certificate_adapter.filter_noncertifying_candidates(target, selections)
    dates = {row["decision_date"] for row in filtered}

    assert "2022-06-27" not in dates
    assert "2025-08-19" in dates
    legacy = next(row for row in selections if row["decision_date"] == "2022-06-27")
    assert "forecast_binding" not in legacy["binding"]
    assert "forecast_explicit_reuse_marker" not in legacy["binding"]
    assert omitted == [{
        "decision_date": "2022-06-27",
        "missing_identity_fields": ["forecast_binding", "forecast_explicit_reuse_marker"],
    }]


def test_june_27_target_uses_same_filter_and_keeps_ten_frozen_payload_hashes():
    _bind()
    saved = _read(
        ROOT / "artifacts/current_run/sustain103_june27_precanary_qualification_v100/"
        "read_only_qualification_result_v100.json"
    )

    observed = candidate.qualification(DATE_SUCCESSOR)

    assert observed == saved["qualification_payload_hashes"]
    assert len(observed) == 10
    assert saved["forecast_binding_evidence"]["date"] == DATE_SUCCESSOR
    assert saved["forecast_binding_evidence"]["binding"] == "EXACT_ACCEPTED_ARTIFACT_CONSUMPTION_ORACLE"
    assert saved["forecast_binding_evidence"]["explicit_reuse"] is True


def test_all_443_inherited_receipts_validate_read_only_and_collect_all_failures():
    """Use the actual production receipt validator for every immutable prefix entry."""
    _bind()
    proof = _read(
        ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/"
        "accepted_prefix_physical_proof_v100.json"
    )
    assert proof["accepted_date_count"] == 443
    assert len(proof["entries"]) == 443
    selections = {row["decision_date"]: row for row in recovery_controller.frozen_rows()}
    governance = recovery_controller.state_governance()
    before_hash = _snapshot_sha(governance.snapshot())
    read_only = _ReadOnlyGovernance(governance)
    validator = recovery_controller.DateOwnedScratchRecoveryLifecycle.validate_receipt
    namespace = validator.__globals__
    original_qualification = namespace["qualification"]
    namespace["qualification"] = candidate.qualification
    candidate.clear_audit()
    failures = []
    passed = set()
    receipt_hashes = {}
    checkpoint_hashes = {}
    try:
        state = read_only.snapshot()
        for entry in proof["entries"]:
            date = entry["date"]
            try:
                if date not in selections:
                    raise AssertionError("prefix date absent from frozen inputs")
                lease_id = entry["lease_id"]
                lease = state["leases"].get(lease_id)
                if lease is None:
                    raise AssertionError("prefix lease absent from governance snapshot")
                date_state = lease.get("dates", {}).get(date)
                accounting = lease.get("accounting", {}).get(date)
                if (not date_state or date_state.get("state") != "COMPLETE_ACCEPTED" or
                        not accounting or accounting.get("receipt_sha256") != entry["receipt_sha256"]):
                    raise AssertionError("lease/accounting acceptance identity mismatch")
                ledger_path = Path(entry["checkpoint_path"])
                ledger_key = str(ledger_path)
                if ledger_key not in checkpoint_hashes:
                    checkpoint_hashes[ledger_key] = hashlib.sha256(ledger_path.read_bytes()).hexdigest()
                if checkpoint_hashes[ledger_key] != entry["checkpoint_file_sha256"]:
                    raise AssertionError("checkpoint physical hash mismatch")
                ledger = _read(ledger_path)
                ledger_date = ledger.get("dates", {}).get(date)
                if (not ledger_date or ledger_date.get("state") != "COMPLETE_ACCEPTED" or
                        ledger_date.get("receipt_sha256") != entry["receipt_sha256"]):
                    raise AssertionError("checkpoint receipt identity mismatch")
                receipt_path = Path(entry["receipt_path"])
                bundle = Path(entry["bundle_path"])
                if receipt_path != bundle / "acceptance_receipt.json":
                    raise AssertionError("proof receipt path disagrees with bundle")
                receipt_key = str(receipt_path)
                if receipt_key not in receipt_hashes:
                    receipt_hashes[receipt_key] = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
                if receipt_hashes[receipt_key] != entry["receipt_sha256"]:
                    raise AssertionError("acceptance receipt physical hash mismatch")
                permit = lease["permit"]
                if not permit.get("immutable_receipt_adapter_sha256"):
                    raise AssertionError("prefix lease does not bind immutable receipt adapter")
                lifecycle = recovery_controller.DateOwnedScratchRecoveryLifecycle(
                    read_only, lease_id, recovery_controller.validated.producer(permit),
                    selection=selections[date], batch_inventory=permit["batch_inventory"],
                )
                receipt = lifecycle.validate_receipt(bundle, date)
                if receipt.get("decision_date") != date:
                    raise AssertionError("validated receipt date mismatch")
                passed.add(date)
            except BaseException as exc:
                failures.append({"date": date, "type": type(exc).__name__, "detail": str(exc)[:1000]})
    finally:
        namespace["qualification"] = original_qualification

    after_hash = _snapshot_sha(governance.snapshot())
    audit = candidate.audit_snapshot()
    report = {
        "inherited_dates_expected": 443,
        "inherited_dates_checked": len(proof["entries"]),
        "receipt_validations_passed": len(passed),
        "unique_dates_passed": len(passed),
        "qualification_calls_with_candidate_selection": len(audit),
        "coarse_certificate_rows_examined": sum(x["coarse_candidates_examined"] for x in audit),
        "full_identity_match_observations": sum(len(x["full_identity_match_dates"]) for x in audit),
        "incomplete_certificate_exclusions": sum(len(x["incomplete_candidates_excluded"]) for x in audit),
        "failures": failures,
        "governance_snapshot_unchanged": before_hash == after_hash,
    }
    print("INHERITED_PREFIX_READ_ONLY_AUDIT=" + json.dumps(report, sort_keys=True))
    assert not failures, json.dumps(failures, sort_keys=True)
    assert len(passed) == 443
    assert before_hash == after_hash
