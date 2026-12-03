from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
from unittest.mock import patch

import pytest

from tools.workflow.owner_authorization import execution_unit_source_qualification_v100 as qualify


ROOT = Path(__file__).resolve().parents[2]
FIXTURE_BASE = ROOT / qualify.ISOLATED_REL


def _fixture_root() -> Path:
    FIXTURE_BASE.mkdir(parents=True, exist_ok=True)
    path = FIXTURE_BASE / uuid.uuid4().hex
    path.mkdir()
    marker = {
        "record_type": "SIGNALFORGE_SOURCE_QUALIFICATION_FIXTURE",
        "fixture_only": True,
        "fixture_id": path.name,
    }
    (path / "owner_source_qualification_fixture_v100.json").write_text(
        json.dumps(marker, sort_keys=True, indent=2) + "\n", encoding="ascii"
    )
    return path


def _input_fn(values: list[str]):
    iterator = iter(values)
    return lambda prompt: next(iterator)


def test_owner_qualification_fixture_approval_is_exact_and_never_canonical() -> None:
    root = _fixture_root()
    try:
        result = qualify.run_owner_action(
            fixture_root=root,
            input_fn=_input_fn([
                "APPROVE SOURCE_QUALIFICATION",
                "Fixture-only serialization test; no owner decision.",
            ]),
        )
        record_path = Path(result["decision_path"])
        record = json.loads(record_path.read_text(encoding="utf-8"))
        evidence = qualify._verify_evidence(ROOT)
        assert result["fixture_only"] is True
        assert result["production_authority_granted"] is False
        assert result["workflow_pointer_changed"] is False
        assert result["governance_registry_written"] is False
        assert record["decision"] == "APPROVE"
        assert record["decision_type"] == "SOURCE_QUALIFICATION"
        assert record["scope"]["source_sha256"] == evidence["source_hashes"]
        assert record["scope"]["release_identity"]["source_inventory_sha256"] == qualify.EXPECTED_INVENTORY_SHA256
        with pytest.raises(qualify.QualificationBlocked, match="FIXTURE_AUTHORITY_CANNOT_BE_USED_AS_PRODUCTION"):
            qualify.validate_production_record(record, evidence)
        assert not (ROOT / qualify.GATE_REL / qualify.DECISION_NAME).exists()
    finally:
        shutil.rmtree(root)


def test_owner_rejection_is_recorded_as_fixture_and_not_reinterpreted() -> None:
    root = _fixture_root()
    try:
        result = qualify.run_owner_action(
            fixture_root=root,
            input_fn=_input_fn([
                "REJECT SOURCE_QUALIFICATION",
                "Fixture-only rejection path.",
            ]),
        )
        record = json.loads(Path(result["decision_path"]).read_text(encoding="utf-8"))
        assert record["decision"] == "REJECT"
        assert record["fixture_only"] is True
        assert result["production_authority_granted"] is False
    finally:
        shutil.rmtree(root)


def test_wrong_identity_or_implicit_decision_cannot_publish() -> None:
    root = _fixture_root()
    try:
        evidence = qualify._verify_evidence(ROOT)
        with pytest.raises(qualify.QualificationBlocked, match="OWNER_IDENTITY_ATTESTATION_MISMATCH"):
            qualify._owner_input(evidence, fixture=False, input_fn=_input_fn(["Not the adopted owner"]))
        with pytest.raises(qualify.QualificationBlocked, match="EXPLICIT_SOURCE_QUALIFICATION_DECISION_REQUIRED"):
            qualify.run_owner_action(
                fixture_root=root,
                input_fn=_input_fn([
                    "APPROVE",
                    "not an exact phrase",
                ]),
            )
        assert not (root / qualify.DECISION_NAME).exists()
    finally:
        shutil.rmtree(root)


def test_source_hash_mismatch_fails_before_owner_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    original = qualify._sha_file

    def mismatch(path: Path) -> str:
        actual = original(path)
        if Path(path).name == qualify.INVENTORY_REL.name:
            return "0" * 64
        return actual

    monkeypatch.setattr(qualify, "_sha_file", mismatch)
    with pytest.raises(qualify.QualificationBlocked, match="SOURCE_INVENTORY_RELEASE_IDENTITY_MISMATCH"):
        qualify._verify_evidence(ROOT)


def test_duplicate_fixture_invocation_reuses_same_immutable_decision() -> None:
    root = _fixture_root()
    try:
        args = dict(
            fixture_root=root,
            input_fn=_input_fn([
                "APPROVE SOURCE_QUALIFICATION",
                "Fixture idempotence test.",
            ]),
        )
        first = qualify.run_owner_action(**args)
        second = qualify.run_owner_action(fixture_root=root, input_fn=lambda _prompt: pytest.fail("unexpected prompt"))
        assert first["decision_physical_sha256"] == second["decision_physical_sha256"]
        assert second["reused_existing_record"] is True
    finally:
        shutil.rmtree(root)


def test_interrupted_pending_owner_record_recovers_without_reprompting() -> None:
    root = _fixture_root()
    try:
        evidence = qualify._verify_evidence(ROOT)
        record = qualify._build_record(
            evidence,
            "APPROVE",
            "ISOLATED SOURCE QUALIFICATION TEST OWNER",
            "Fixture pending-publication recovery.",
            fixture=True,
        )
        pending = root / (qualify.DECISION_NAME + ".pending")
        pending.write_bytes(qualify._record_bytes(record))
        result = qualify.run_owner_action(
            fixture_root=root,
            input_fn=lambda _prompt: pytest.fail("pending owner decision must be recovered without reprompt"),
        )
        assert result["owner_decision"] == "APPROVE"
        assert result["fixture_only"] is True
        assert (root / qualify.DECISION_NAME).is_file()
        assert not pending.exists()
    finally:
        shutil.rmtree(root)


def test_recomputed_digest_cannot_expand_approved_scope() -> None:
    evidence = qualify._verify_evidence(ROOT)
    record = qualify._build_record(
        evidence,
        "APPROVE",
        "ISOLATED SOURCE QUALIFICATION TEST OWNER",
        "Fixture scope validation.",
        fixture=True,
    )
    record["scope"]["limits_and_exclusions"].append("Permit live execution.")
    record["record_sha256"] = qualify._decision_digest(record)
    with pytest.raises(qualify.QualificationBlocked, match="OWNER_SOURCE_DECISION_BINDING_OR_DIGEST_INVALID"):
        qualify._validate_record(record, evidence, fixture=True)


def test_fixture_cli_entrypoint_requires_explicit_scripted_mode_and_records_only_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    root = _fixture_root()
    try:
        monkeypatch.setenv("SIGNALFORGE_FIXTURE_SCRIPTED_INPUT", "1")
        answers = iter([
            "APPROVE SOURCE_QUALIFICATION",
            "Fixture CLI entrypoint test.",
        ])
        with patch("builtins.input", side_effect=lambda _prompt: next(answers)):
            exit_code = qualify.main(["--fixture-root", str(root)])
        assert exit_code == 0
        record = json.loads((root / qualify.DECISION_NAME).read_text(encoding="utf-8"))
        assert record["fixture_only"] is True
        assert record["decision_type"] == "SOURCE_QUALIFICATION"
        assert record["scope"]["operation"] == qualify.OPERATION
    finally:
        shutil.rmtree(root)


def test_fresh_windows_python_subprocess_records_only_fixture_authority() -> None:
    root = _fixture_root()
    try:
        env = os.environ.copy()
        env["SIGNALFORGE_FIXTURE_SCRIPTED_INPUT"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "tools.workflow.owner_authorization.execution_unit_source_qualification_v100",
             "--fixture-root", str(root)],
            cwd=ROOT,
            env=env,
            input="APPROVE SOURCE_QUALIFICATION\nFresh subprocess fixture only.\n",
            text=True,
            capture_output=True,
            timeout=45,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        output_start = proc.stdout.rfind('{"decision":')
        assert output_start >= 0, proc.stdout
        result = json.loads(proc.stdout[output_start:])
        record = json.loads((root / qualify.DECISION_NAME).read_text(encoding="utf-8"))
        assert result["fixture_only"] is True
        assert result["production_authority_granted"] is False
        assert record["fixture_only"] is True
        assert record["decision"] == "APPROVE"
        assert not (ROOT / qualify.GATE_REL / qualify.DECISION_NAME).exists()
    finally:
        shutil.rmtree(root)
