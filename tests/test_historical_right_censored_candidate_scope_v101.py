from __future__ import annotations

import hashlib
import json
import copy
from pathlib import Path

import pytest

from tools.workflow.historical_replay import canonical_full_range_historical_decision_data_orchestrator_v101 as orchestrator
from tools.workflow.historical_replay import signalforge_single_operator_history_v101 as history
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v108 as batch_v108


TAIL = ("2026-08-24", "2026-08-25", "2026-08-26")


def _manifest(day: str) -> dict:
    return {
        "artifact_type": "signalforge_registered_historical_source_partition_manifest_v100",
        "decision_date": day,
        "status": "READY_FOR_FULL_MATERIALIZATION",
        "future_bindings": 0,
        "cross_date_bindings": 0,
        "source_synthesis": 0,
        "latest_fallback": 0,
        "manual_path_edits": 0,
        "sources": {
            "at_time_quote": {"status": "PRESENT"},
            "greeks_eod": {"status": "PRESENT"},
            "open_interest": {"status": "PRESENT"},
            "surface_inputs": {"status": "PRESENT"},
        },
    }


@pytest.mark.parametrize("day", TAIL)
def test_only_right_censored_tail_dates_enter_stage13_candidate_scope(day: str):
    assert orchestrator.resolve_session_role(day) == "RIGHT_CENSORED"
    orchestrator.validate_right_censored_candidate_manifest(day, _manifest(day), 13)
    result = orchestrator.stage13_completion_result(day, Path("manifest"), Path("checkpoint"), {}, {}, {}, "RIGHT_CENSORED")
    assert result["status"] == "STAGE_13_COMPLETE"
    assert result["session_role"] == "RIGHT_CENSORED"
    assert result["outcome_availability"] == "RIGHT_CENSORED_NOT_AVAILABLE_FOR_OUTCOME_DEPENDENT_ANALYSIS"


def test_august27_retains_right_censored_role_but_is_not_candidate_authorized():
    assert orchestrator.resolve_session_role("2026-08-27") == "RIGHT_CENSORED"
    with pytest.raises(RuntimeError, match="RIGHT_CENSORED_CANDIDATE_DATE_NOT_AUTHORIZED"):
        orchestrator.validate_right_censored_candidate_manifest("2026-08-27", _manifest("2026-08-27"), 13)


@pytest.mark.parametrize("mutation, expected", [
    ("future_bindings", "RIGHT_CENSORED_CANDIDATE_SOURCE_SCOPE_INVALID"),
    ("cross_date_bindings", "RIGHT_CENSORED_CANDIDATE_SOURCE_SCOPE_INVALID"),
    ("source_synthesis", "RIGHT_CENSORED_CANDIDATE_SOURCE_SCOPE_INVALID"),
    ("missing_quote", "RIGHT_CENSORED_CANDIDATE_REQUIRED_SOURCE_MISSING"),
])
def test_tail_scope_rejects_future_cross_date_or_missing_sources(mutation: str, expected: str):
    day = TAIL[0]
    payload = _manifest(day)
    if mutation == "missing_quote":
        payload["sources"].pop("at_time_quote")
    else:
        payload[mutation] = 1
    with pytest.raises(RuntimeError, match=expected):
        orchestrator.validate_right_censored_candidate_manifest(day, payload, 13)


def test_tail_scope_rejects_august27_and_outcome_dependent_stage():
    with pytest.raises(RuntimeError, match="RIGHT_CENSORED_CANDIDATE_DATE_NOT_AUTHORIZED"):
        orchestrator.validate_right_censored_candidate_manifest("2026-08-27", _manifest("2026-08-27"), 13)
    with pytest.raises(RuntimeError, match="RIGHT_CENSORED_OUTCOME_DEPENDENT_STAGE_PROHIBITED"):
        orchestrator.validate_right_censored_candidate_manifest(TAIL[0], _manifest(TAIL[0]), 14)


def _identity(controller: str, engine: str) -> dict:
    sources = {
        "controller": controller,
        "orchestrator": engine,
        "source_index": "index",
        "date_source_manifest": "manifest",
        "stage_02_HISTORICAL_OPTION_CHAIN": "stage-02",
    }
    return {"sources": sources, "fingerprint": history.canonical_sha(sources)}


def test_failed_date_resume_requires_exact_v108_binding(monkeypatch: pytest.MonkeyPatch):
    batch_root = Path("C:/v108_fixture/campaign")
    run_root = batch_root / "run_2026-08-24"
    manifest_path = Path("C:/v108_fixture/manifest_2026-08-24.json")
    payload = _manifest(TAIL[0])
    encoded_payload = json.dumps(payload)
    manifest_sha = hashlib.sha256(encoded_payload.encode()).hexdigest()
    old = _identity("controller-old", "orchestrator-old")
    new = _identity("controller-new", "orchestrator-new")
    ledger = {
        "decision_date": TAIL[0],
        "source_identity": old,
    }
    tail_binding = {
        "date": TAIL[0],
        "manifest_path": str(manifest_path.resolve()),
        "manifest_sha256": manifest_sha,
        "manifest_payload_identity": history.canonical_sha(payload),
        "predecessor_source_identity": old,
        "successor_source_identity": new,
    }
    transition = {
        "schema": history.TAIL_RUNTIME_TRANSITION_SCHEMA,
        "batch_root": str(batch_root.resolve()),
        "activation_date": "2026-08-24",
        "completed_prefix_count": 785,
        "predecessor_orchestrator_sha256": "orchestrator-old",
        "successor_orchestrator_sha256": "orchestrator-new",
        "predecessor_single_date_controller_sha256": "controller-old",
        "successor_single_date_controller_sha256": "controller-new",
        "tail_date_bindings": [tail_binding],
    }
    transition["canonical_sha256"] = history.canonical_sha(transition)
    encoded_transition = json.dumps(transition)
    real_is_symlink = Path.is_symlink
    real_is_file = Path.is_file
    real_read_text = Path.read_text
    transition_path = batch_root / history.TAIL_RUNTIME_TRANSITION_FILENAME

    def fake_is_symlink(self: Path) -> bool:
        return False if self == transition_path else real_is_symlink(self)

    def fake_is_file(self: Path) -> bool:
        return True if self == transition_path else real_is_file(self)

    def fake_read_text(self: Path, *args, **kwargs) -> str:
        return encoded_transition if self == transition_path else real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)
    monkeypatch.setattr(Path, "is_file", fake_is_file)
    monkeypatch.setattr(Path, "read_text", fake_read_text)
    assert history._verified_tail_transition_binding(run_root, ledger, new, manifest_path, payload, manifest_sha)
    assert history._verified_tail_transition_binding(
        run_root, ledger, new, manifest_path, payload, "0" * 64
    ) is None
    ledger["decision_date"] = "2026-08-27"
    assert history._verified_tail_transition_binding(run_root, ledger, new, manifest_path, payload, manifest_sha) is None


def test_disposable_copy_of_stopped_campaign_metadata_accepts_only_verified_785_prefix():
    root = Path("artifacts/current_run/operator_historical_runs/standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104").resolve()
    live = batch._read_manifest(root)
    plan_path = Path(live["campaign_plan"]["path"])
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    disposable = copy.deepcopy(live)
    bindings = batch_v108._check_tail_dates(root, disposable, plan, initial=True)
    assert len(bindings) == 3
    assert [item["date"] for item in bindings] == list(TAIL)
    assert all(item["changed_source_keys"] == ["controller", "orchestrator"] for item in bindings)

    tampered = copy.deepcopy(disposable)
    tampered["dates"][0]["status"] = "PENDING"
    with pytest.raises(batch.BatchError, match="V108_COMPLETED_PREFIX_OR_OWNER_STATE_INVALID"):
        batch_v108._check_tail_dates(root, tampered, plan, initial=True)
