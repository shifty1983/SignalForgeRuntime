"""One-release owner-operated SOURCE_QUALIFICATION for execution-unit v101.

This is deliberately pinned to one exact 15-file source inventory and its
existing bounded validation artifacts. It records a separate charter decision
only; it does not write a governance registry, workflow pointer, permit, lease,
or production state.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid
from typing import Any, Callable, Iterator

# Make the documented repository-root command work with the repository venv
# even when the package has not been installed editable into that interpreter.
REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from tools.workflow.owner_authorization import owner_authorize_v100 as owner_base


ROOT = REPO_ROOT
GATE_REL = Path("artifacts/current_run/514_stage15_stage16_execution_cost_unit_boundary_v101")
INVENTORY_REL = GATE_REL / "implementation_source_inventory_v101.json"
REPORT_REL = GATE_REL / "result_v101.json"
ROWS_REL = GATE_REL / "corrected_stage15_stage16_comparison.jsonl"
VALIDATION_REL = GATE_REL / "qualification_validation_report_v100.json"
TECHNICAL_REVIEW_REL = GATE_REL / "technical_review_v100.md"
DECISION_NAME = "owner_source_qualification_decision_v100.json"
DECISION_TYPE = "SOURCE_QUALIFICATION"
OPERATION = "QUALIFY_SIGNALFORGE_EXECUTION_UNIT_CORRECTION_V101"
EXPECTED_CHARTER_SHA256 = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
EXPECTED_INVENTORY_SHA256 = "f0ac971a7e5aeaf57d16b4412f127898f57604d1a01a29c995d9486ac3dc6afa"
EXPECTED_REPORT_SHA256 = "bdbfd8176f637ba82e4efa8f7017a5f87ff358263389cf555ba10d5c146a1685"
EXPECTED_ROWS_SHA256 = "1f145ac60ba37b6060614b1572d17cca7a55e9b1cee8ace82a0fb87301d52e67"
EXPECTED_VALIDATION_SHA256 = "852d342f8382069f3055ccf1f8c1e675b6c730ab2f78259810f0826cd931c637"
EXPECTED_REVIEW_SHA256 = "4edb0ae2fc5b998d6022ef3bed4f7abd27bbc0c9115c3b9f12baf05d9f971c94"
EXPECTED_SOURCE_COUNT = 15
ISOLATED_REL = Path("artifacts/current_run/.isolated/execution_unit_source_qualification_v100")


class QualificationBlocked(RuntimeError):
    pass


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise QualificationBlocked(f"EVIDENCE_FILE_MISSING_OR_LINK:{path}")
    return _sha_bytes(path.read_bytes())


def _read_json(path: Path, code: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise QualificationBlocked(code)
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise QualificationBlocked(code) from exc
    if not isinstance(value, dict):
        raise QualificationBlocked(code)
    return value


def _canonical_bytes(value: Any) -> bytes:
    return owner_base.canonical(value)


def _decision_digest(record: dict[str, Any]) -> str:
    return owner_base.digest({**record, "record_sha256": None})


def _verify_adopted_authority(repo: Path) -> dict[str, Any]:
    adoption = owner_base.verify_adoption(repo)
    charter = repo / adoption["charter"]["path"]
    if _sha_file(charter) != EXPECTED_CHARTER_SHA256:
        raise QualificationBlocked("ADOPTED_CHARTER_HASH_MISMATCH")
    if adoption.get("owner", {}).get("full_identity") != adoption.get("owner", {}).get("stable_owner_identifier"):
        raise QualificationBlocked("ADOPTED_OWNER_IDENTITY_INVALID")
    return adoption


def _verify_source_inventory(repo: Path) -> tuple[dict[str, Any], dict[str, str]]:
    path = repo / INVENTORY_REL
    physical = _sha_file(path)
    if physical != EXPECTED_INVENTORY_SHA256:
        raise QualificationBlocked("SOURCE_INVENTORY_RELEASE_IDENTITY_MISMATCH")
    inventory = _read_json(path, "SOURCE_INVENTORY_INVALID")
    sources = inventory.get("sources")
    if inventory.get("artifact_type") != "signalforge_execution_cost_unit_boundary_source_inventory" or \
            inventory.get("version") != "v101" or not isinstance(sources, list) or \
            len(sources) != EXPECTED_SOURCE_COUNT:
        raise QualificationBlocked("SOURCE_INVENTORY_SCHEMA_OR_COUNT_INVALID")
    source_hashes: dict[str, str] = {}
    for item in sources:
        if not isinstance(item, dict):
            raise QualificationBlocked("SOURCE_INVENTORY_ROW_INVALID")
        rel = item.get("path")
        expected = item.get("sha256")
        if not isinstance(rel, str) or not re.fullmatch(r"[0-9a-f]{64}", str(expected)) or rel in source_hashes:
            raise QualificationBlocked("SOURCE_INVENTORY_BINDING_INVALID")
        declared_path = repo / Path(rel)
        if declared_path.is_symlink():
            raise QualificationBlocked(f"SOURCE_PATH_IS_LINK:{rel}")
        candidate = declared_path.resolve()
        try:
            candidate.relative_to(repo.resolve())
        except ValueError as exc:
            raise QualificationBlocked("SOURCE_PATH_ESCAPES_REPOSITORY") from exc
        if _sha_file(candidate) != expected:
            raise QualificationBlocked(f"SOURCE_HASH_MISMATCH:{rel}")
        source_hashes[rel.replace("\\", "/")] = expected
    return inventory, source_hashes


def _verify_evidence(repo: Path) -> dict[str, Any]:
    adoption = _verify_adopted_authority(repo)
    inventory, source_hashes = _verify_source_inventory(repo)
    report_path = repo / REPORT_REL
    rows_path = repo / ROWS_REL
    validation_path = repo / VALIDATION_REL
    review_path = repo / TECHNICAL_REVIEW_REL
    report_sha = _sha_file(report_path)
    rows_sha = _sha_file(rows_path)
    validation_sha = _sha_file(validation_path)
    review_sha = _sha_file(review_path)
    if report_sha != EXPECTED_REPORT_SHA256 or rows_sha != EXPECTED_ROWS_SHA256 or \
            validation_sha != EXPECTED_VALIDATION_SHA256 or review_sha != EXPECTED_REVIEW_SHA256:
        raise QualificationBlocked("QUALIFICATION_EVIDENCE_HASH_MISMATCH")
    report = _read_json(report_path, "COMPARISON_REPORT_INVALID")
    validation = _read_json(validation_path, "VALIDATION_REPORT_INVALID")
    if report.get("decision") != "BOUNDED_CORRECTED_UNIT_COMPARISON_COMPLETE" or \
            report.get("production_or_historical_result") is not False or \
            report.get("sample_rows_per_era") != 48 or \
            report.get("implementation_source_inventory", {}).get("sha256") != EXPECTED_INVENTORY_SHA256 or \
            report.get("output", {}).get("sha256") != EXPECTED_ROWS_SHA256 or \
            report.get("output", {}).get("rows") != 96:
        raise QualificationBlocked("BOUNDED_COMPARISON_BINDING_INVALID")
    source_input_evidence = []
    source_inputs = report.get("source_inputs")
    if not isinstance(source_inputs, dict) or not source_inputs:
        raise QualificationBlocked("COMPARISON_SOURCE_INPUT_BINDINGS_MISSING")
    for label, item in sorted(source_inputs.items()):
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or \
                not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256"))):
            raise QualificationBlocked(f"COMPARISON_SOURCE_INPUT_BINDING_INVALID:{label}")
        rel = item["path"]
        path = repo / Path(rel)
        if path.is_symlink() or _sha_file(path) != item["sha256"]:
            raise QualificationBlocked(f"COMPARISON_SOURCE_INPUT_HASH_MISMATCH:{label}")
        source_input_evidence.append({"path": rel.replace("\\", "/"), "sha256": item["sha256"]})
    if validation.get("decision") != "ENGINEERING_VALIDATION_COMPLETE" or \
            validation.get("source_inventory", {}).get("sha256") != EXPECTED_INVENTORY_SHA256 or \
            validation.get("source_inventory", {}).get("source_count") != EXPECTED_SOURCE_COUNT or \
            validation.get("focused_tests", {}).get("passed") != 17 or \
            validation.get("focused_tests", {}).get("failed") != 0 or \
            validation.get("static_checks", {}).get("compiled_source_count") != EXPECTED_SOURCE_COUNT or \
            validation.get("static_checks", {}).get("compile_failures") != 0 or \
            validation.get("static_checks", {}).get("scoped_git_diff_check") != "PASS" or \
            validation.get("bounded_comparison", {}).get("sha256") != EXPECTED_REPORT_SHA256 or \
            validation.get("bounded_comparison", {}).get("row_output_sha256") != EXPECTED_ROWS_SHA256:
        raise QualificationBlocked("ENGINEERING_VALIDATION_REPORT_BINDING_INVALID")
    source_path = Path(__file__).resolve()
    try:
        source_path.relative_to(repo.resolve())
    except ValueError as exc:
        raise QualificationBlocked("OWNER_QUALIFICATION_TOOL_OUTSIDE_REPOSITORY") from exc
    utility_sha = _sha_file(source_path)
    adoption_path = repo / "artifacts/current_run/signalforge_single_owner_governance_charter_v100/charter_adoption_decision_v101.json"
    evidence = [
        {"path": str(INVENTORY_REL).replace("\\", "/"), "sha256": EXPECTED_INVENTORY_SHA256},
        {"path": str(REPORT_REL).replace("\\", "/"), "sha256": report_sha},
        {"path": str(ROWS_REL).replace("\\", "/"), "sha256": rows_sha},
        {"path": str(VALIDATION_REL).replace("\\", "/"), "sha256": validation_sha},
        {"path": str(TECHNICAL_REVIEW_REL).replace("\\", "/"), "sha256": review_sha},
        {"path": "docs/recovery/signalforge_single_owner_governance_charter_v100.md", "sha256": EXPECTED_CHARTER_SHA256},
        {"path": str(adoption_path.relative_to(repo)).replace("\\", "/"), "sha256": _sha_file(adoption_path)},
        {"path": str(source_path.relative_to(repo)).replace("\\", "/"), "sha256": utility_sha},
    ]
    evidence.extend(source_input_evidence)
    evidence.sort(key=lambda item: item["path"])
    return {
        "adoption": adoption,
        "inventory": inventory,
        "source_hashes": source_hashes,
        "evidence": evidence,
        "report": report,
        "validation": validation,
        "source_inventory_sha256": EXPECTED_INVENTORY_SHA256,
        "validation_report_sha256": validation_sha,
        "technical_review_sha256": review_sha,
        "automated_result_sha256": validation_sha,
        "utility_sha256": utility_sha,
    }


def _fixture_destination(repo: Path, fixture_root: Path) -> Path:
    base = (repo / ISOLATED_REL).resolve()
    root = Path(fixture_root).resolve()
    try:
        root.relative_to(base)
    except ValueError as exc:
        raise QualificationBlocked("FIXTURE_ROOT_OUTSIDE_ISOLATED_AUTHORITY") from exc
    marker = _read_json(root / "owner_source_qualification_fixture_v100.json", "FIXTURE_MARKER_REQUIRED")
    if marker.get("record_type") != "SIGNALFORGE_SOURCE_QUALIFICATION_FIXTURE" or \
            marker.get("fixture_only") is not True or marker.get("fixture_id") != root.name:
        raise QualificationBlocked("FIXTURE_MARKER_INVALID")
    return root / DECISION_NAME


@contextmanager
def _publication_lock(path: Path) -> Iterator[None]:
    """OS-released exclusive lock; the small lock file is retained for stable inode identity."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+b")
    try:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
            os.fsync(stream.fileno())
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise QualificationBlocked("OWNER_DECISION_PUBLICATION_ALREADY_ACTIVE") from exc
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise QualificationBlocked("OWNER_DECISION_PUBLICATION_ALREADY_ACTIVE") from exc
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    finally:
        stream.close()


def _validate_record(record: dict[str, Any], evidence: dict[str, Any], *, fixture: bool) -> None:
    scope = record.get("scope", {})
    validation = record.get("validation", {})
    if record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or \
            record.get("record_version") != "v100" or record.get("decision_type") != DECISION_TYPE or \
            record.get("decision") not in ("APPROVE", "REJECT") or \
            not isinstance(record.get("rationale"), str) or not record["rationale"].strip() or \
            not re.fullmatch(r"EXEC_UNIT_SOURCE_QUAL_[0-9]{8}T[0-9]{6}Z_[0-9a-f]{32}", str(record.get("decision_id"))) or \
            scope.get("operation") != OPERATION or \
            scope.get("source_sha256") != evidence["source_hashes"] or \
            scope.get("release_identity") != {
                "id": "EXECUTION_UNIT_CORRECTION_V101",
                "source_inventory_path": str(INVENTORY_REL).replace("\\", "/"),
                "source_inventory_sha256": EXPECTED_INVENTORY_SHA256,
                "source_count": EXPECTED_SOURCE_COUNT,
            } or \
            scope.get("artifact_paths") != sorted(evidence["source_hashes"]) or \
            scope.get("evidence") != evidence["evidence"] or \
            scope.get("limits_and_exclusions") != _limits_and_exclusions() or \
            validation.get("commands") != _validation_commands() or \
            validation.get("automated_result_sha256") != evidence["automated_result_sha256"] or \
            validation.get("separate_technical_review_sha256") != evidence["technical_review_sha256"] or \
            validation.get("interpreter") != f"{sys.executable} ({sys.version.split()[0]})" or \
            record.get("record_sha256") != _decision_digest(record):
        raise QualificationBlocked("OWNER_SOURCE_DECISION_BINDING_OR_DIGEST_INVALID")
    try:
        timestamp = dt.datetime.fromisoformat(str(record.get("decided_at_utc", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        raise QualificationBlocked("OWNER_DECISION_TIMESTAMP_INVALID") from exc
    if timestamp.tzinfo != dt.timezone.utc:
        raise QualificationBlocked("OWNER_DECISION_TIMESTAMP_NOT_UTC")
    if record.get("fixture_only") is not fixture:
        raise QualificationBlocked("FIXTURE_AUTHORITY_CANNOT_BE_USED_AS_PRODUCTION_SOURCE_DECISION")
    owner = record.get("owner", {})
    if fixture:
        if owner.get("authority") != "ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY":
            raise QualificationBlocked("FIXTURE_OWNER_AUTHORITY_INVALID")
    else:
        adopted = evidence["adoption"].get("owner", {})
        if owner.get("full_identity") != adopted.get("full_identity") or \
                owner.get("authority") != f"SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER under adopted charter SHA-256 {EXPECTED_CHARTER_SHA256}":
            raise QualificationBlocked("OWNER_IDENTITY_OR_CHARTER_ROLE_MISMATCH")


def _limits_and_exclusions() -> list[str]:
    return [
        "Exact execution-unit v101 15-file source inventory only; no future source versions.",
        "No Stage 02-13 calculation, source, historical result, or construction-universe change is authorized.",
        "No full-universe valuation, expectancy training, ranking, portfolio selection, order emission, or live execution.",
        "Bounded 2021/2026 comparisons are retrospective research sensitivity evidence, not observed fills or production results.",
        "Fees remain unmodeled; structural fill probabilities remain uncalibrated assumptions.",
        "This source decision grants no policy amendment, permit, lease, worker, campaign, or production execution authority.",
    ]


def _validation_commands() -> list[str]:
    return [
        "PYTHONPATH=src .venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q tests/test_single_date_execution_fill_adapter_v100.py tests/test_existing_position_action_generator_v100.py tests/test_existing_position_action_generation_model_basis_v100.py tests/test_execution_cost_dollarization_v101.py",
        ".venv/Scripts/python.exe -B compile-check for the exact 15 inventoried Python files",
        "git diff --check scoped to the exact 15 inventoried files",
        "Verify result_v101.json and all 96 comparison rows against their recorded SHA-256 values",
    ]


def _publish(destination: Path, record: dict[str, Any], evidence: dict[str, Any], *, fixture: bool) -> dict[str, Any]:
    pending = destination.with_name(destination.name + ".pending")
    lock_path = destination.with_name(destination.name + ".lock")
    with _publication_lock(lock_path):
        latest = _verify_evidence(ROOT)
        if latest["source_hashes"] != evidence["source_hashes"] or latest["evidence"] != evidence["evidence"]:
            raise QualificationBlocked("EVIDENCE_CHANGED_DURING_OWNER_DECISION")
        if destination.exists():
            existing = _read_json(destination, "EXISTING_OWNER_DECISION_INVALID")
            _validate_record(existing, latest, fixture=fixture)
            if _sha_file(destination) == _sha_bytes(_record_bytes(existing)):
                return _publication_result(destination, existing, fixture, reused=True)
            raise QualificationBlocked("EXISTING_OWNER_DECISION_PHYSICAL_HASH_INVALID")
        if pending.exists():
            recovered = _read_json(pending, "PENDING_OWNER_DECISION_INVALID")
            _validate_record(recovered, latest, fixture=fixture)
            if recovered.get("decision") not in ("APPROVE", "REJECT") or not recovered.get("rationale"):
                raise QualificationBlocked("PENDING_OWNER_DECISION_INCOMPLETE")
            owner_base.atomic_move_no_replace_write_through(pending, destination)
            published = _read_json(destination, "PUBLISHED_OWNER_DECISION_INVALID")
            _validate_record(published, latest, fixture=fixture)
            return _publication_result(destination, published, fixture, reused=False)
        payload = _record_bytes(record)
        owner_base.write_exclusive_durable(pending, payload)
        owner_base.atomic_move_no_replace_write_through(pending, destination)
        published = _read_json(destination, "PUBLISHED_OWNER_DECISION_INVALID")
        _validate_record(published, latest, fixture=fixture)
        if _sha_file(destination) != _sha_bytes(payload):
            raise QualificationBlocked("PUBLISHED_OWNER_DECISION_PHYSICAL_HASH_INVALID")
        return _publication_result(destination, published, fixture, reused=False)


def _record_bytes(record: dict[str, Any]) -> bytes:
    return (json.dumps(record, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def _publication_result(path: Path, record: dict[str, Any], fixture: bool, *, reused: bool) -> dict[str, Any]:
    return {
        "decision": "OWNER_SOURCE_QUALIFICATION_RECORDED_FIXTURE_ONLY" if fixture else "OWNER_SOURCE_QUALIFICATION_DECISION_RECORDED",
        "owner_decision": record["decision"],
        "decision_path": str(path),
        "decision_physical_sha256": _sha_file(path),
        "decision_canonical_sha256": record["record_sha256"],
        "source_inventory_sha256": EXPECTED_INVENTORY_SHA256,
        "fixture_only": fixture,
        "reused_existing_record": reused,
        "production_authority_granted": False,
        "workflow_pointer_changed": False,
        "governance_registry_written": False,
    }


def _build_record(evidence: dict[str, Any], decision: str, owner_identity: str, rationale: str, *, fixture: bool) -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    owner = {
        "full_identity": owner_identity,
        "authority": "ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY" if fixture else
        f"SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER under adopted charter SHA-256 {EXPECTED_CHARTER_SHA256}",
    }
    record: dict[str, Any] = {
        "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
        "record_version": "v100",
        "decision_id": f"EXEC_UNIT_SOURCE_QUAL_{now:%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex}",
        "decision_type": DECISION_TYPE,
        "decision": decision,
        "owner": owner,
        "decided_at_utc": now.isoformat().replace("+00:00", "Z"),
        "scope": {
            "operation": OPERATION,
            "release_identity": {
                "id": "EXECUTION_UNIT_CORRECTION_V101",
                "source_inventory_path": str(INVENTORY_REL).replace("\\", "/"),
                "source_inventory_sha256": EXPECTED_INVENTORY_SHA256,
                "source_count": EXPECTED_SOURCE_COUNT,
            },
            "artifact_paths": sorted(evidence["source_hashes"]),
            "source_sha256": evidence["source_hashes"],
            "evidence": evidence["evidence"],
            "limits_and_exclusions": _limits_and_exclusions(),
        },
        "validation": {
            "commands": _validation_commands(),
            "interpreter": f"{sys.executable} ({sys.version.split()[0]})",
            "automated_result_sha256": evidence["automated_result_sha256"],
            "separate_technical_review_sha256": evidence["technical_review_sha256"],
        },
        "rationale": rationale,
        "supersedes_decision_id": None,
        "record_sha256": None,
        "fixture_only": fixture,
    }
    record["record_sha256"] = _decision_digest(record)
    return record


def _owner_input(evidence: dict[str, Any], *, fixture: bool, input_fn: Callable[[str], str]) -> tuple[str, str, str]:
    if fixture:
        identity = "ISOLATED SOURCE QUALIFICATION TEST OWNER"
        expected = "ISOLATED SOURCE QUALIFICATION TEST OWNER"
    else:
        owner = evidence["adoption"].get("owner", {})
        expected = str(owner.get("full_identity", ""))
        identity = input_fn(f"Enter adopted System Owner identity exactly ({expected}): ").strip()
    if not expected or identity != expected:
        raise QualificationBlocked("OWNER_IDENTITY_ATTESTATION_MISMATCH")
    if fixture:
        answer = input_fn("Type exactly APPROVE SOURCE_QUALIFICATION or REJECT SOURCE_QUALIFICATION: ").strip()
    else:
        answer = input_fn("Type exactly APPROVE SOURCE_QUALIFICATION or REJECT SOURCE_QUALIFICATION: ").strip()
    if answer not in ("APPROVE SOURCE_QUALIFICATION", "REJECT SOURCE_QUALIFICATION"):
        raise QualificationBlocked("EXPLICIT_SOURCE_QUALIFICATION_DECISION_REQUIRED")
    rationale = input_fn("Enter decision rationale: ").strip()
    if not rationale:
        raise QualificationBlocked("OWNER_RATIONALE_REQUIRED")
    return identity, answer.split()[0], rationale


def run_owner_action(*, repo: Path = ROOT, fixture_root: Path | None = None,
                     input_fn: Callable[[str], str] | None = None) -> dict[str, Any]:
    repo = Path(repo).resolve()
    if input_fn is None:
        input_fn = input
    fixture = fixture_root is not None
    evidence = _verify_evidence(repo)
    if fixture:
        destination = _fixture_destination(repo, Path(fixture_root))
    else:
        destination = repo / GATE_REL / DECISION_NAME
    try:
        destination.resolve().relative_to(repo.resolve())
    except ValueError as exc:
        raise QualificationBlocked("DECISION_DESTINATION_ESCAPES_REPOSITORY") from exc
    print("Execution-unit source qualification: exact release and evidence")
    print(f"source inventory: {INVENTORY_REL} sha256={EXPECTED_INVENTORY_SHA256} files={EXPECTED_SOURCE_COUNT}")
    print(f"validation report: {VALIDATION_REL} sha256={evidence['validation_report_sha256']}")
    print(f"technical review: {TECHNICAL_REVIEW_REL} sha256={evidence['technical_review_sha256']}")
    print("focused regression: 17 passed; 0 failed")
    print("bounded comparison: 96 rows (48 each from 2021 and 2026); retrospective only")
    print("scope: the exact Stage 15/16 execution-cost unit correction; no live or portfolio authority")
    print("fixture-only authority:" if fixture else "owner decision required:", fixture)
    if destination.exists():
        existing = _read_json(destination, "EXISTING_OWNER_DECISION_INVALID")
        _validate_record(existing, evidence, fixture=fixture)
        return _publication_result(destination, existing, fixture, reused=True)
    if destination.with_name(destination.name + ".pending").exists():
        # An interrupted atomic publication already contains the owner's
        # completed, digest-valid choice. Recover it before asking for another.
        return _publish(destination, {}, evidence, fixture=fixture)
    owner_identity, decision, rationale = _owner_input(evidence, fixture=fixture, input_fn=input_fn)
    # Bind the decision to evidence re-read after the owner interaction.
    if _verify_evidence(repo)["evidence"] != evidence["evidence"]:
        raise QualificationBlocked("QUALIFICATION_EVIDENCE_CHANGED_DURING_OWNER_INTERACTION")
    record = _build_record(evidence, decision, owner_identity, rationale, fixture=fixture)
    return _publish(destination, record, evidence, fixture=fixture)


def validate_production_record(record: dict[str, Any], evidence: dict[str, Any]) -> None:
    """Canonical acceptance callers must reject isolated test records."""
    _validate_record(record, evidence, fixture=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Owner-operated execution-unit source qualification")
    parser.add_argument("--fixture-root", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.fixture_root:
            if os.environ.get("SIGNALFORGE_FIXTURE_SCRIPTED_INPUT") != "1":
                raise QualificationBlocked("FIXTURE_INTERACTION_MODE_NOT_ENABLED")
        elif not sys.stdin.isatty() or not sys.stdout.isatty():
            raise QualificationBlocked("OWNER_INTERACTIVE_CONSOLE_REQUIRED")
        result = run_owner_action(fixture_root=args.fixture_root)
        print(json.dumps(result, sort_keys=True))
        return 0
    except QualificationBlocked as exc:
        print("OWNER_SOURCE_QUALIFICATION_BLOCKED:" + str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"OWNER_SOURCE_QUALIFICATION_BLOCKED:UNEXPECTED:{type(exc).__name__}:{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
