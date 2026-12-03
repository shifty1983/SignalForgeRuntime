"""Isolated candidate for the streamlined recovery governance boundary.

This module deliberately has no canonical registry writer and performs no
production operation.  Its registry migration, owner-record fixtures, and
campaign simulation are confined to a marked .isolated root.  The owner
recording helper is an interactive serializer only; it never decides for the
owner and stores a decision as pending policy evidence, not registry acceptance.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import types
import uuid
from typing import Any, Callable

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as recovery

ROOT = Path(__file__).resolve().parents[3]
CHARTER_SHA256 = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
ADOPTION_PATH = Path("artifacts/current_run/signalforge_single_owner_governance_charter_v100/charter_adoption_decision_v101.json")
BASE_SEQUENCE = 78
BASE_HEAD = "4e87be85f3fe09a496d03cde5906b9e798488ec314e533ed17ba8aac3567e941"
BASE_FILES_SHA256 = "288902615acbbb48d343e62c1b48063976f4cd5c4b96af7d0d2fc72ff1252147"
GAP_PATH = "artifacts/storage_governance/3638523009/admission_state_v100.json"
GAP_EXPECTED_SHA256 = "b2413ff10c2d6d856da839bf91092db6980eb5ba99b1c1f3e53c13ac527740fc"
GAP_CURRENT_SHA256 = "812dc69a6b85470f09eadf67e4daaec1943fefcef8d173f95a5888c2e291252c"
OLD_ATTEMPT = "b6d0a70da88a4888903ee5d6734b9158"
CONSUMED_SUCCESSOR_ATTEMPT = "7762ceaa377644fd9b4ecda9a03e4f00"
EVENT_TYPE = "SIGNALFORGE_STREAMLINED_RECOVERY_EVENT_V100"
FIXTURE_MARKER = {"record_type": "SIGNALFORGE_STREAMLINED_RECOVERY_FIXTURE",
                  "fixture_only": True, "production_authority": False}
DECISION_ORDER = ("POLICY_ACCEPTANCE", "SOURCE_QUALIFICATION",
                  "EVIDENCE_GAP_DISPOSITION", "FRESH_LINEAGE_AUTHORIZATION",
                  "HISTORICAL_CAMPAIGN_AUTHORIZATION")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
ID32 = re.compile(r"[0-9a-f]{32}\Z")


class RecoveryGovernanceBlocked(RuntimeError):
    """Fail-closed candidate validation error."""


def parse_owner_phrase(phrase: str, decision_type: str) -> str:
    """Parse only the exact explicit phrase; no default or implied approval."""
    if phrase == f"APPROVE {decision_type}":
        return "APPROVE"
    if phrase == f"REJECT {decision_type}":
        return "REJECT"
    raise RecoveryGovernanceBlocked("OWNER_DECISION_PHRASE_MISMATCH")


def require(ok: bool, code: str) -> None:
    if not ok:
        raise RecoveryGovernanceBlocked(code)


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def sha_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    p = Path(path)
    require(p.is_file() and not p.is_symlink(), "REGULAR_JSON_REQUIRED")
    try:
        value = json.loads(p.read_bytes())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RecoveryGovernanceBlocked("JSON_INVALID") from exc
    require(isinstance(value, dict), "JSON_OBJECT_REQUIRED")
    return value


def fixture_root(path: Path) -> Path:
    root = Path(path).resolve()
    isolated = (ROOT / "artifacts/current_run/.isolated").resolve()
    require(root != isolated and root.is_relative_to(isolated) and not Path(path).is_symlink(),
            "FIXTURE_ROOT_OUTSIDE_ISOLATED")
    marker = read_json(root / "streamlined_fixture_marker.json")
    require(marker == {**FIXTURE_MARKER, "fixture_id": root.name}, "FIXTURE_MARKER_INVALID")
    return root


def publish_no_replace(target: Path, raw: bytes) -> None:
    """Durably publish complete bytes with the repository's no-replace primitive."""
    target = Path(target)
    if target.exists():
        require(target.read_bytes() == raw, "IMMUTABLE_PUBLICATION_CONFLICT")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    pending = target.parent / (".p-" + hashlib.sha256(raw).hexdigest()[:20])
    if pending.exists():
        require(pending.read_bytes() == raw, "PENDING_PUBLICATION_CONFLICT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    try:
        v102.v100._move_file_write_through(pending, target)
    except OSError:
        require(target.is_file() and target.read_bytes() == raw, "ATOMIC_PUBLICATION_FAILED")


def verify_adopted_owner(repo: Path = ROOT) -> dict[str, Any]:
    """Read-only verification of the charter authority used by the serializer."""
    repo = Path(repo).resolve()
    charter = repo / "docs/recovery/signalforge_single_owner_governance_charter_v100.md"
    require(sha_file(charter) == CHARTER_SHA256, "CHARTER_HASH_MISMATCH")
    adoption = read_json(repo / ADOPTION_PATH)
    require(adoption.get("record_sha256") == digest({**adoption, "record_sha256": None}) and
            adoption.get("decision") == "APPROVE" and
            adoption.get("decision_type") == "CHARTER_ADOPTION" and
            adoption.get("scope", {}).get("source_sha256", {}).get(
                "docs/recovery/signalforge_single_owner_governance_charter_v100.md") == CHARTER_SHA256,
            "CHARTER_ADOPTION_INVALID")
    owner = adoption.get("owner", {})
    require(owner.get("full_identity") == owner.get("stable_owner_identifier") and
            bool(owner.get("full_identity")), "CHARTER_OWNER_INVALID")
    return adoption


def create_owner_decision_interactive(*, decision_type: str, operation: str,
                                      scope: dict[str, Any], evidence: dict[str, str],
                                      rationale: str, repo: Path = ROOT,
                                      input_fn: Callable[[str], str] = input,
                                      fixture_root_path: Path | None = None) -> Path:
    """Serialize an owner-entered decision; never append it to a registry.

    This is proposed bootstrap tooling, not an accepted production command.
    It records only after the human enters the adopted identity and explicit
    action phrase.  The decision remains pending separate policy acceptance.
    """
    adoption = verify_adopted_owner(repo)
    require(decision_type in ("POLICY_ACCEPTANCE", "SOURCE_QUALIFICATION",
                              "EVIDENCE_GAP_DISPOSITION", "FRESH_LINEAGE_AUTHORIZATION",
                              "HISTORICAL_CAMPAIGN_AUTHORIZATION"),
            "DECISION_TYPE_UNSUPPORTED")
    require(operation and rationale.strip() and evidence, "OWNER_DECISION_INPUT_INCOMPLETE")
    _validate_proposed_owner_scope(decision_type, scope, evidence)
    fixture_mode = fixture_root_path is not None
    if fixture_mode:
        fixture = fixture_root(fixture_root_path)
        owner = "FIXTURE_OWNER_NOT_HUMAN"
    else:
        owner = adoption["owner"]["full_identity"]
    typed_identity = input_fn("Enter your full owner identity exactly as adopted: ").strip()
    require(typed_identity == owner, "OWNER_IDENTITY_MISMATCH")
    phrase = input_fn(f"Type APPROVE {decision_type} or REJECT {decision_type}: ").strip()
    decision = parse_owner_phrase(phrase, decision_type)
    for rel, expected in evidence.items():
        require(HEX64.fullmatch(str(expected)), "EVIDENCE_HASH_INVALID")
        p = (Path(repo).resolve() / rel).resolve()
        require(p.is_relative_to(Path(repo).resolve()) and not p.is_symlink() and p.is_file() and
                sha_file(p) == expected, "OWNER_EVIDENCE_HASH_MISMATCH:" + rel)
    timestamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    campaign_approved = decision_type == "HISTORICAL_CAMPAIGN_AUTHORIZATION" and decision == "APPROVE"
    record = {
        "record_type": ("FIXTURE_OWNER_DECISION_NOT_PRODUCTION" if fixture_mode else
                        "SIGNALFORGE_OWNER_GOVERNANCE_DECISION"), "record_version": "v100",
        "decision_id": "SG-" + decision_type + "-" + uuid.uuid4().hex,
        "decision_type": decision_type, "decision": decision,
        "owner": ({"identity": owner, "fixture_only": True} if fixture_mode else
                  {"full_identity": owner, "stable_owner_identifier": owner,
                   "authority": f"SYSTEM_OWNER under adopted charter SHA-256 {CHARTER_SHA256}"}),
        "decided_at_utc": timestamp,
        "scope": {"operation": operation, "scope_class": "ADMINISTRATIVE_ONLY",
                  "artifact_paths": sorted(evidence), "source_sha256": dict(sorted(evidence.items())),
                  **scope, "fixture_only": fixture_mode,
                  "production_authority_granted": False if fixture_mode else campaign_approved,
                  "campaign_authority_granted": False if fixture_mode else campaign_approved},
        "rationale": rationale.strip(), "supersedes_decision_id": None,
        "record_sha256": None,
    }
    record["record_sha256"] = digest(record)
    out = (fixture / "owner_decisions" if fixture_mode else
           Path(repo).resolve() / "artifacts/current_run/sustain103_streamlined_recovery_v100/owner_decisions")
    out.mkdir(parents=True, exist_ok=True)
    target = out / (record["decision_id"] + ".json")
    publish_no_replace(target, canonical(record) + b"\n")
    return target


def verify_fixture_owner_decision(path: Path, *, fixture: Path,
                                  decision_type: str | None = None) -> dict[str, Any]:
    """Validate a test-only serialized owner choice; it can never grant authority."""
    fixture = fixture_root(fixture)
    path = Path(path).resolve()
    require(path.is_relative_to(fixture) and path != fixture and not path.is_symlink(),
            "FIXTURE_OWNER_RECORD_PATH_INVALID")
    record = read_json(path)
    require(path.read_bytes() == canonical(record) + b"\n" and
            record.get("record_sha256") == digest({**record, "record_sha256": None}) and
            record.get("record_type") == "FIXTURE_OWNER_DECISION_NOT_PRODUCTION" and
            record.get("decision_type") in DECISION_ORDER and
            (decision_type is None or record.get("decision_type") == decision_type) and
            record.get("owner") == {"identity": "FIXTURE_OWNER_NOT_HUMAN", "fixture_only": True} and
            record.get("scope", {}).get("fixture_only") is True and
            record.get("scope", {}).get("production_authority_granted") is False and
            record.get("scope", {}).get("campaign_authority_granted") is False,
            "FIXTURE_OWNER_DECISION_INVALID")
    require(record.get("decision") in ("APPROVE", "REJECT") and
            record.get("rationale", "").strip() and record.get("decided_at_utc"),
            "FIXTURE_OWNER_DECISION_INCOMPLETE")
    return record


def validate_production_owner_decision(path: Path, decision_type: str, *,
                                       repo: Path = ROOT,
                                       require_approval: bool = False) -> dict[str, Any]:
    """Read-only consumer for a human-authored, non-fixture owner record.

    This verifies the adopted charter identity, canonical digest, physical
    evidence, role, timestamp, decision type, and authority limits. It never
    publishes the record or advances a registry.
    """
    repo = Path(repo).resolve()
    adoption = verify_adopted_owner(repo)
    path = Path(path).resolve()
    owner_dir = repo / "artifacts/current_run/sustain103_streamlined_recovery_v100/owner_decisions"
    require(path.is_relative_to(owner_dir) and path != owner_dir and not path.is_symlink(),
            "PRODUCTION_OWNER_RECORD_PATH_INVALID")
    record = read_json(path)
    require(path.read_bytes() == canonical(record) + b"\n" and
            record.get("record_sha256") == digest({**record, "record_sha256": None}),
            "PRODUCTION_OWNER_RECORD_DIGEST_INVALID")
    require(record.get("record_type") == "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" and
            record.get("record_version") == "v100" and
            record.get("decision_type") == decision_type and
            decision_type in DECISION_ORDER,
            "PRODUCTION_OWNER_RECORD_TYPE_INVALID")
    expected_owner = adoption["owner"]
    owner = record.get("owner", {})
    require(owner.get("full_identity") == expected_owner.get("full_identity") and
            owner.get("stable_owner_identifier") == expected_owner.get("stable_owner_identifier") and
            owner.get("authority") == f"SYSTEM_OWNER under adopted charter SHA-256 {CHARTER_SHA256}",
            "PRODUCTION_OWNER_IDENTITY_OR_AUTHORITY_INVALID")
    require(record.get("decision") in ("APPROVE", "REJECT") and
            isinstance(record.get("decision_id"), str) and record["decision_id"].startswith("SG-") and
            isinstance(record.get("rationale"), str) and bool(record["rationale"].strip()),
            "PRODUCTION_OWNER_DECISION_INCOMPLETE")
    try:
        stamp = datetime.fromisoformat(str(record.get("decided_at_utc", "")).replace("Z", "+00:00"))
        require(stamp.tzinfo is not None and stamp.utcoffset().total_seconds() == 0 and
                stamp <= datetime.now(timezone.utc), "PRODUCTION_OWNER_TIMESTAMP_INVALID")
    except (ValueError, TypeError, AttributeError) as exc:
        raise RecoveryGovernanceBlocked("PRODUCTION_OWNER_TIMESTAMP_INVALID") from exc
    scope = record.get("scope", {})
    campaign_approval = decision_type == "HISTORICAL_CAMPAIGN_AUTHORIZATION" and record["decision"] == "APPROVE"
    require(scope.get("fixture_only") is False and
            scope.get("production_authority_granted") is campaign_approval and
            scope.get("campaign_authority_granted") is campaign_approval,
            "PRODUCTION_OWNER_SCOPE_AUTHORITY_INVALID")
    evidence = scope.get("source_sha256", {})
    require(isinstance(evidence, dict), "PRODUCTION_OWNER_EVIDENCE_INVALID")
    for relative, expected in evidence.items():
        require(HEX64.fullmatch(str(expected)), "OWNER_EVIDENCE_HASH_INVALID")
        target = (repo / relative).resolve()
        require(target.is_relative_to(repo) and not target.is_symlink() and target.is_file() and
                sha_file(target) == expected, "OWNER_EVIDENCE_HASH_MISMATCH:" + relative)
    if decision_type in ("POLICY_ACCEPTANCE", "SOURCE_QUALIFICATION"):
        _validate_proposed_owner_scope(decision_type, scope, evidence)
    elif decision_type == "EVIDENCE_GAP_DISPOSITION":
        require(scope.get("historical_payload_verified") is False and
                scope.get("historical_gap") == {
                    "path": GAP_PATH, "expected_sha256": GAP_EXPECTED_SHA256,
                    "current_sha256": GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"},
                "RECOVERY_DISPOSITION_SCOPE_INVALID")
    elif decision_type == "FRESH_LINEAGE_AUTHORIZATION":
        require(scope.get("scope_class") == "ADMINISTRATIVE_ONLY" and
                scope.get("date") == "2023-06-27" and scope.get("lineage_sequence") == 3 and
                scope.get("parent_attempt_ids") == [OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT] and
                ID32.fullmatch(str(scope.get("attempt_id", ""))) and
                scope.get("attempt_id") not in (OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT) and
                scope.get("exception_attempt_id") == scope.get("attempt_id") and
                scope.get("max_attempts") == 1 and scope.get("retry_dates") == [] and
                scope.get("production_authority_granted") is False and
                all(HEX64.fullmatch(str(scope.get(field, ""))) for field in
                    ("namespace_sha256", "release_sha256", "source_map_sha256",
                     "prefix_proof_sha256")),
                "FRESH_LINEAGE_SCOPE_INVALID")
    elif decision_type == "HISTORICAL_CAMPAIGN_AUTHORIZATION":
        validate_campaign(scope, fixture_mode=False)
        require(scope.get("production_authority_granted") is (record["decision"] == "APPROVE") and
                scope.get("campaign_authority_granted") is (record["decision"] == "APPROVE"),
                "CAMPAIGN_OWNER_AUTHORITY_FLAG_INVALID")
    if require_approval:
        require(record["decision"] == "APPROVE", "OWNER_DECISION_NOT_APPROVED")
    return record


def _validate_proposed_owner_scope(decision_type: str, scope: dict[str, Any],
                                   evidence: dict[str, str]) -> None:
    """Validate the minimum proposed amendment bindings before owner prompting."""
    require(isinstance(scope, dict) and isinstance(evidence, dict), "OWNER_SCOPE_INVALID")
    if decision_type == "POLICY_ACCEPTANCE":
        require(scope.get("scope_class") == "ADMINISTRATIVE_ONLY" and
                scope.get("historical_payload_verified") is False and
                scope.get("base_sequence") == BASE_SEQUENCE and scope.get("base_head") == BASE_HEAD and
                scope.get("policy_sha256") in evidence.values() and
                scope.get("permit_issuance_authorized") is False and
                scope.get("live_production_authorized") is False,
                "POLICY_BOOTSTRAP_SCOPE_INVALID")
    elif decision_type == "SOURCE_QUALIFICATION":
        sources = scope.get("runtime_sources")
        required_release_bindings = (
            "release_sha256", "source_inventory_sha256", "release_manifest_sha256",
            "validation_report_sha256", "technical_review_sha256",
        )
        require(scope.get("scope_class") == "ADMINISTRATIVE_ONLY" and isinstance(sources, dict) and sources and
                scope.get("runtime_source_set_sha256") == digest(sources) and
                scope.get("validation_report_sha256") in evidence.values() and
                scope.get("technical_review_sha256") in evidence.values() and
                all(HEX64.fullmatch(str(scope.get(field, ""))) and
                    scope[field] in evidence.values()
                    for field in required_release_bindings) and
                all(evidence.get(relative) == expected
                    for relative, expected in sources.items()) and
                scope.get("permit_issuance_authorized") is False and
                scope.get("live_production_authorized") is False,
                "SOURCE_RELEASE_EVIDENCE_BINDING_INVALID")
    elif decision_type == "EVIDENCE_GAP_DISPOSITION":
        require(scope.get("historical_payload_verified") is False and
                scope.get("historical_gap", {}).get("path") == GAP_PATH and
                scope.get("historical_gap", {}).get("expected_sha256") == GAP_EXPECTED_SHA256 and
                scope.get("historical_gap", {}).get("current_sha256") == GAP_CURRENT_SHA256 and
                scope.get("historical_gap", {}).get("status") == "UNRECOVERED_UNVERIFIED",
                "RECOVERY_DISPOSITION_SCOPE_INVALID")
    elif decision_type == "FRESH_LINEAGE_AUTHORIZATION":
        require(scope.get("date") == "2023-06-27" and
                scope.get("lineage_sequence") == 3 and
                scope.get("parent_attempt_ids") == [OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT] and
                ID32.fullmatch(str(scope.get("attempt_id", ""))) and
                scope.get("attempt_id") not in (OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT) and
                scope.get("max_attempts") == 1 and scope.get("retry_dates") == [] and
                HEX64.fullmatch(str(scope.get("new_namespace_sha256", ""))) and
                scope.get("production_authority_granted") is False,
                "FRESH_LINEAGE_SCOPE_INVALID")
    elif decision_type == "HISTORICAL_CAMPAIGN_AUTHORIZATION":
        validate_campaign(scope, fixture_mode=False)


def verify_base(registry: Path, *, repo: Path = ROOT) -> dict[str, Any]:
    """Use the existing strict legacy verifier plus its one declared evidence gap."""
    try:
        result = recovery.legacy_registry(Path(registry), repo=repo)
    except v102.RegistrySuccessorError as exc:
        raise RecoveryGovernanceBlocked("LEGACY_PREFIX_VERIFICATION_FAILED:" + str(exc)) from exc
    require(result.get("event_count") == BASE_SEQUENCE and result.get("head_sha256") == BASE_HEAD and
            result.get("base_files_sha256") == BASE_FILES_SHA256 and
            result.get("event_integrity_verified") is True and
            result.get("historical_payload_verified") is False, "BASE_REGISTRY_OR_GAP_INVALID")
    return result


def _fixture_event(sequence: int, event_type: str, prior: str, body: dict[str, Any]) -> dict[str, Any]:
    event = {"record_type": EVENT_TYPE, "fixture_only": True,
             "production_authority_granted": False, "sequence": sequence,
             "event_id": digest([sequence, event_type, prior, body])[:32],
             "event_type": event_type, "occurred_at_utc": datetime.now(timezone.utc).isoformat(),
             "historical_payload_verified": False, "body": body,
             "previous_record_sha256": prior, "record_sha256": None}
    event["record_sha256"] = digest(event)
    return event


def migrate_fixture_registry(source: Path, destination: Path, *, fixture: Path,
                             repo: Path = ROOT) -> dict[str, Any]:
    """Copy and extend only a marked fixture; the canonical root is read-only."""
    fixture = fixture_root(fixture)
    source, destination = Path(source).resolve(), Path(destination).resolve()
    require(destination.is_relative_to(fixture) and destination != fixture,
            "MIGRATION_DESTINATION_OUTSIDE_FIXTURE")
    base = verify_base(source, repo=repo)
    rows = v102._event_files(source)
    destination.mkdir(parents=True, exist_ok=True)
    require(not destination.is_symlink(), "MIGRATION_DESTINATION_SYMLINK")
    for _, _, src in rows[:BASE_SEQUENCE]:
        target = destination / src.name
        raw = src.read_bytes()
        if target.exists():
            require(target.read_bytes() == raw, "MIGRATION_PREFIX_CONFLICT")
        else:
            with target.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
    copied = {p.name: sha_file(p) for p in sorted(destination.glob("*.json"))
              if int(p.name.split("_", 1)[0]) <= BASE_SEQUENCE}
    require(len(copied) == BASE_SEQUENCE and digest(copied) == BASE_FILES_SHA256,
            "MIGRATION_PREFIX_NOT_BYTE_EXACT")
    bridge = {"base_sequence": BASE_SEQUENCE, "base_head_sha256": BASE_HEAD,
              "base_files_sha256": BASE_FILES_SHA256, "historical_gap": {
                  "path": GAP_PATH, "expected_sha256": GAP_EXPECTED_SHA256,
                  "current_sha256": GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"},
              "historical_payload_verified": False, "fixture_id": fixture.name}
    prior = base["head_sha256"]
    existing_migrations = [p for seq, _, p in v102._event_files(destination) if seq == 79]
    require(len(existing_migrations) <= 1, "MIGRATION_EVENT_DUPLICATE")
    if existing_migrations:
        target = existing_migrations[0]
        existing = read_json(target)
        require(existing.get("body") == bridge and existing.get("previous_record_sha256") == prior and
                existing.get("record_sha256") == digest({**existing, "record_sha256": None}) and
                target.read_bytes() == canonical(existing) + b"\n", "MIGRATION_EVENT_CONFLICT")
    else:
        event = _fixture_event(79, "FIXTURE_REGISTRY_EPOCH_MIGRATION", prior, bridge)
        raw = canonical(event) + b"\n"
        target = destination / f"{event['sequence']:08d}_{event['event_id']}.json"
        publish_no_replace(target, raw)
    return verify_fixture_registry(destination, fixture=fixture, repo=repo)


def verify_fixture_registry(registry: Path, *, fixture: Path, repo: Path = ROOT) -> dict[str, Any]:
    fixture = fixture_root(fixture)
    registry = Path(registry).resolve()
    require(registry.is_relative_to(fixture), "REGISTRY_OUTSIDE_FIXTURE")
    base = verify_base(registry, repo=repo)
    rows = v102._event_files(registry)
    require(len(rows) >= BASE_SEQUENCE + 1, "MIGRATION_BRIDGE_REQUIRED")
    previous = BASE_HEAD
    out = []
    for seq, _, path in rows[BASE_SEQUENCE:]:
        event = read_json(path)
        require(seq == event.get("sequence") and event.get("record_type") == EVENT_TYPE and
                event.get("fixture_only") is True and event.get("production_authority_granted") is False and
                event.get("historical_payload_verified") is False and
                event.get("previous_record_sha256") == previous and
                event.get("record_sha256") == digest({**event, "record_sha256": None}) and
                path.read_bytes() == canonical(event) + b"\n", "SUCCESSOR_CHAIN_INVALID")
        if seq == 79:
            body = event.get("body", {})
            require(event.get("event_type") == "FIXTURE_REGISTRY_EPOCH_MIGRATION" and
                    body.get("base_sequence") == BASE_SEQUENCE and
                    body.get("base_head_sha256") == BASE_HEAD and
                    body.get("base_files_sha256") == BASE_FILES_SHA256 and
                    body.get("historical_gap", {}).get("expected_sha256") == GAP_EXPECTED_SHA256 and
                    body.get("historical_gap", {}).get("current_sha256") == GAP_CURRENT_SHA256 and
                    body.get("historical_gap", {}).get("status") == "UNRECOVERED_UNVERIFIED",
                    "MIGRATION_BRIDGE_INVALID")
        else:
            expected_type = DECISION_ORDER[seq - 80] if 80 <= seq < 80 + len(DECISION_ORDER) else None
            require(expected_type is not None and event.get("event_type") == "FIXTURE_OWNER_DECISION:" + expected_type,
                    "DECISION_ORDER_OR_TYPE_INVALID")
            body = event.get("body", {})
            decision_index = seq - 80
            if "owner_decision_ref" in body:
                ref = body["owner_decision_ref"]
                owner_path = Path(ref.get("path", "")).resolve()
                require(owner_path.is_relative_to(fixture) and not owner_path.is_symlink() and
                        sha_file(owner_path) == ref.get("physical_sha256"),
                        "OWNER_DECISION_REFERENCE_INVALID")
                owner_record = verify_fixture_owner_decision(
                    owner_path, fixture=fixture, decision_type=expected_type)
                require(owner_record.get("decision") == "APPROVE" and
                        owner_record.get("record_sha256") == ref.get("record_sha256") and
                        {k: v for k, v in body.items() if k not in
                         ("owner", "owner_decision_ref", "predecessor_decision_event_sha256")} ==
                        owner_record.get("scope"),
                        "OWNER_DECISION_SCOPE_BINDING_INVALID")
            if decision_index > 0:
                require(body.get("predecessor_decision_event_sha256") == previous,
                        "ADMIN_DECISION_PREDECESSOR_INVALID")
            if decision_index == 0:
                require(body.get("base_sequence") == BASE_SEQUENCE and
                        body.get("base_head") == BASE_HEAD and
                        body.get("base_files_sha256") == BASE_FILES_SHA256 and
                        body.get("scope_class") == "ADMINISTRATIVE_ONLY" and
                        body.get("historical_payload_verified") is False and
                        body.get("permit_issuance_authorized") is False and
                        body.get("live_production_authorized") is False and
                        HEX64.fullmatch(str(body.get("policy_sha256", ""))),
                        "POLICY_EVENT_SCOPE_INVALID")
            elif decision_index == 1:
                require(body.get("runtime_sources") and
                        body.get("runtime_source_set_sha256") == digest(body["runtime_sources"]) and
                        body.get("runtime_sources") == out[-1].get("body", {}).get("runtime_sources") and
                        HEX64.fullmatch(str(body.get("release_sha256", ""))) and
                        HEX64.fullmatch(str(body.get("source_map_sha256", ""))) and
                        HEX64.fullmatch(str(body.get("validation_report_sha256", ""))) and
                        HEX64.fullmatch(str(body.get("technical_review_sha256", ""))),
                        "SOURCE_EVENT_SCOPE_INVALID")
            elif decision_index == 2:
                require(body.get("historical_payload_verified") is False and
                        body.get("historical_gap") == {
                            "path": GAP_PATH, "expected_sha256": GAP_EXPECTED_SHA256,
                            "current_sha256": GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"},
                        "GAP_DISPOSITION_EVENT_INVALID")
            elif decision_index == 3:
                require(body.get("date") == "2023-06-27" and body.get("lineage_sequence") == 3 and
                        body.get("parent_attempt_ids") == [OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT] and
                        ID32.fullmatch(str(body.get("attempt_id", ""))) and
                        body.get("attempt_id") not in (OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT) and
                        body.get("max_attempts") == 1 and body.get("retry_dates") == [] and
                        HEX64.fullmatch(str(body.get("new_namespace_sha256", ""))),
                        "FRESH_LINEAGE_EVENT_INVALID")
            elif decision_index == 4:
                validate_campaign(body, fixture_mode=True)
                source_body = out[2].get("body", {})
                lineage_body = out[4].get("body", {})
                require(body.get("release_sha256") == source_body.get("release_sha256") and
                        body.get("source_map_sha256") == source_body.get("source_map_sha256") and
                        body.get("exceptional_attempt_id", lineage_body.get("attempt_id")) ==
                        lineage_body.get("attempt_id"),
                        "CAMPAIGN_AUTHORITY_BINDING_INVALID")
        previous = event["record_sha256"]
        out.append(event)
    pending = list(registry.glob(".pending-*")) + list(registry.glob(".p-*"))
    require(not pending, "PENDING_WRITE_PRESENT")
    decisions = []
    for event in out:
        et = event.get("event_type", "")
        if et.startswith("FIXTURE_OWNER_DECISION:"):
            decisions.append({"decision_type": et.split(":", 1)[1],
                              "decision": "APPROVE", "scope": event.get("body", {}),
                              "record_sha256": digest(event.get("body", {}))})
    prior_events = [read_json(path) for seq, _, path in rows[:BASE_SEQUENCE]]
    if len(decisions) >= 2:
        require(decisions[1]["scope"].get("runtime_sources") and
                decisions[0]["scope"].get("runtime_sources") == decisions[1]["scope"].get("runtime_sources"),
                "POLICY_SOURCE_BINDING_MISMATCH")
    return {"event_count": BASE_SEQUENCE + len(out), "head_sha256": previous,
            "base_head_sha256": BASE_HEAD, "base_files_sha256": BASE_FILES_SHA256,
            "event_integrity_verified": True, "historical_payload_verified": False,
            "fixture_only": True, "production_authority_granted": False,
            "pending_write_count": 0, "events": prior_events + out, "decisions": decisions,
            "forward_source_qualified": len(decisions) >= 2,
            "new_attempt_authorized": len(decisions) >= 4,
            "campaign_authorized": len(decisions) == len(DECISION_ORDER)}


def bind_fixture_runtime_context(registry: Path, *, fixture: Path,
                                 runtime_module: types.ModuleType):
    """Bind the candidate runtime's real source-context guard through a strict fixture view.

    This is not a production resolver. It proves whether the existing candidate
    guard can consume the successor event view in an isolated child process.
    """
    fixture = fixture_root(fixture)
    registry = Path(registry).resolve()
    verified = verify_fixture_registry(registry, fixture=fixture)
    require(verified.get("forward_source_qualified") is True and len(verified["decisions"]) >= 2,
            "FORWARD_SOURCE_QUALIFICATION_REQUIRED")
    namespace = dict(runtime_module.bind_source_context.__globals__)
    original_registry = runtime_module.bind_source_context.__globals__["registry"]
    view = types.SimpleNamespace(
        __file__=original_registry.__file__, DATE="2023-06-27", require=require, sha=sha_file,
        verify_registry=lambda path, root: verify_fixture_registry(path, fixture=fixture))
    namespace["registry"] = view
    bind_fn = types.FunctionType(runtime_module.bind_source_context.__code__, namespace,
                                 runtime_module.bind_source_context.__name__,
                                 runtime_module.bind_source_context.__defaults__,
                                 runtime_module.bind_source_context.__closure__)
    bind_fn.__kwdefaults__ = runtime_module.bind_source_context.__kwdefaults__
    qualify_original = runtime_module.qualification
    qualify_fn = types.FunctionType(qualify_original.__code__, namespace, qualify_original.__name__,
                                    qualify_original.__defaults__, qualify_original.__closure__)
    qualify_fn.__kwdefaults__ = qualify_original.__kwdefaults__
    bound = bind_fn(registry, root=fixture)
    return types.SimpleNamespace(verified=bound, qualification=qualify_fn,
                                 lifecycle=runtime_module.bind_lifecycle(qualified_lookup=qualify_fn))


def append_fixture_decision(registry: Path, *, fixture: Path, decision_type: str,
                            scope: dict[str, Any], owner: str = "FIXTURE_OWNER_NOT_HUMAN",
                            repo: Path = ROOT,
                            owner_decision_path: Path | None = None) -> dict[str, Any]:
    fixture = fixture_root(fixture)
    registry = Path(registry).resolve()
    require(registry.is_relative_to(fixture), "REGISTRY_OUTSIDE_FIXTURE")
    state = verify_fixture_registry(registry, fixture=fixture, repo=repo)
    require(decision_type in DECISION_ORDER, "DECISION_TYPE_INVALID")
    require(owner == "FIXTURE_OWNER_NOT_HUMAN", "FIXTURE_OWNER_INVALID")
    body = dict(scope)
    expected_index = state["event_count"] - BASE_SEQUENCE - 1
    decision_index = DECISION_ORDER.index(decision_type)
    if decision_index > 0:
        if expected_index > decision_index:
            predecessor = next((e for e in state["events"]
                if e.get("sequence") == BASE_SEQUENCE + 1 + decision_index), None)
            require(predecessor is not None, "ADMIN_DECISION_PREDECESSOR_MISSING")
            body["predecessor_decision_event_sha256"] = predecessor["record_sha256"]
        elif expected_index == decision_index:
            body["predecessor_decision_event_sha256"] = state["head_sha256"]
    owner_ref = None
    if owner_decision_path is not None:
        decision = verify_fixture_owner_decision(owner_decision_path, fixture=fixture,
                                                 decision_type=decision_type)
        if decision.get("decision") != "APPROVE":
            return {**state, "owner_decision_rejected": True,
                    "decision_id": decision.get("decision_id"),
                    "registry_advanced": False}
        require(decision.get("scope") == scope, "OWNER_DECISION_SCOPE_BINDING_INVALID")
        owner_ref = {"path": str(Path(owner_decision_path).resolve()),
                     "physical_sha256": sha_file(Path(owner_decision_path)),
                     "record_sha256": decision["record_sha256"]}
    body["owner"] = owner
    body["fixture_only"] = True
    body["production_authority_granted"] = False
    body["historical_payload_verified"] = False
    if owner_ref is not None:
        body["owner_decision_ref"] = owner_ref
    if decision_type == "EVIDENCE_GAP_DISPOSITION":
        require(body.get("historical_gap") == {
            "path": GAP_PATH, "expected_sha256": GAP_EXPECTED_SHA256,
            "current_sha256": GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"},
            "GAP_DISPOSITION_INVALID")
    if decision_type == "FRESH_LINEAGE_AUTHORIZATION":
        require(body.get("date") == "2023-06-27" and body.get("lineage_sequence") == 3 and
                body.get("parent_attempt_ids") == [OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT] and
                ID32.fullmatch(str(body.get("attempt_id", ""))) and
                body.get("attempt_id") not in (OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT) and
                body.get("max_attempts") == 1 and body.get("retry_dates") == [] and
                HEX64.fullmatch(str(body.get("new_namespace_sha256", ""))),
                "FRESH_LINEAGE_SCOPE_INVALID")
    if decision_type == "HISTORICAL_CAMPAIGN_AUTHORIZATION":
        validate_campaign(body, fixture_mode=True)
    requested_type = "FIXTURE_OWNER_DECISION:" + decision_type
    if expected_index > decision_index:
        prior_event = next((e for e in state["events"]
                            if e.get("sequence") == BASE_SEQUENCE + 2 + decision_index), None)
        require(prior_event is not None and prior_event.get("event_type") == requested_type and
                prior_event.get("body") == body, "CONFLICTING_DECISION_REPLAY")
        return state
    require(expected_index == decision_index, "GATE_ORDER_INVALID")
    event = _fixture_event(state["event_count"] + 1,
                           requested_type,
                           state["head_sha256"], body)
    path = registry / f"{event['sequence']:08d}_{event['event_id']}.json"
    publish_no_replace(path, canonical(event) + b"\n")
    return verify_fixture_registry(registry, fixture=fixture, repo=repo)


def append_fixture_owner_decision(registry: Path, decision_path: Path, *,
                                  fixture: Path, repo: Path = ROOT) -> dict[str, Any]:
    """Consume an immutable fixture owner record; rejection never advances."""
    fixture = fixture_root(fixture)
    decision = verify_fixture_owner_decision(decision_path, fixture=fixture)
    return append_fixture_decision(registry, fixture=fixture,
        decision_type=decision["decision_type"], scope=decision["scope"],
        owner_decision_path=decision_path, repo=repo)


def validate_campaign(scope: dict[str, Any], *, fixture_mode: bool = False) -> dict[str, Any]:
    """Validate one finite campaign envelope; no per-date owner decisions."""
    dates = scope.get("dates")
    require(isinstance(dates, list) and dates and all(isinstance(d, str) for d in dates),
            "CAMPAIGN_DATES_REQUIRED")
    require(dates == sorted(set(dates)), "CAMPAIGN_DATES_NOT_UNIQUE_SORTED")
    require(type(scope.get("max_dates")) is int and scope["max_dates"] == len(dates),
            "CAMPAIGN_MAX_DATES_INVALID")
    for day in dates:
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError as exc:
            raise RecoveryGovernanceBlocked("CAMPAIGN_DATE_INVALID") from exc
    require(type(scope.get("max_workers")) is int and scope["max_workers"] == 1 and
            type(scope.get("max_attempts_per_date")) is int and scope["max_attempts_per_date"] == 1 and
            scope.get("automatic_retry") is False and scope.get("stop_on_first_failure") is True,
            "CAMPAIGN_EXECUTION_LIMITS_INVALID")
    require(type(scope.get("storage_floor_bytes")) is int and scope["storage_floor_bytes"] >= 70 * 1024**3 and
            type(scope.get("reserve_bytes")) is int and scope["reserve_bytes"] >= 5 * 1024**3,
            "CAMPAIGN_CAPACITY_LIMITS_INVALID")
    require(HEX64.fullmatch(str(scope.get("release_sha256", ""))) and
            HEX64.fullmatch(str(scope.get("source_map_sha256", ""))) and
            HEX64.fullmatch(str(scope.get("plan_sha256", ""))), "CAMPAIGN_BINDINGS_INVALID")
    require(scope.get("scope_class") == "FIXTURE_ONLY" if fixture_mode else
            scope.get("scope_class") == "BOUNDED_HISTORICAL_CAMPAIGN",
            "CAMPAIGN_SCOPE_CLASS_INVALID")
    if "2023-06-27" in dates:
        require(HEX64.fullmatch(str(scope.get("exceptional_lineage_authorization_sha256", ""))) and
                ID32.fullmatch(str(scope.get("exceptional_attempt_id", ""))) and
                scope.get("exceptional_attempt_id") not in (OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT) and
                scope.get("exceptional_parent_attempt_ids") == [OLD_ATTEMPT, CONSUMED_SUCCESSOR_ATTEMPT],
                "JUNE27_EXCEPTION_AUTHORITY_REQUIRED")
    return {"dates": dates, "max_dates": len(dates), "max_workers": 1,
            "max_attempts_per_date": 1, "automatic_retry": False,
            "stop_on_first_failure": True, "historical_payload_verified": False}


def simulate_fixture_campaign(scope: dict[str, Any], *, fixture: Path,
                              fail_date: str | None = None) -> dict[str, Any]:
    """Exercise campaign progression without reconstruction or production outputs."""
    fixture = fixture_root(fixture)
    checked = validate_campaign(scope, fixture_mode=True)
    states = []
    for index, date in enumerate(checked["dates"]):
        if date == fail_date:
            states.append({"date": date, "status": "FIXTURE_STOPPED_ON_FAILURE",
                           "historical_output": False, "production_acceptance": False})
            break
        states.append({"date": date, "status": "FIXTURE_BOUNDARY_ADVANCED",
                       "batch_index": index // 2, "owner_interaction": False,
                       "historical_output": False, "production_acceptance": False})
    record = {"record_type": "FIXTURE_CAMPAIGN_SIMULATION_NOT_PRODUCTION",
              "fixture_only": True, "production_authority_granted": False,
              "historical_payload_verified": False, "states": states,
              "unexecuted_dates": checked["dates"][len(states):],
              "reconstruction_calls": 0, "publication_calls": 0,
              "receipt_writes": 0, "accounting_writes": 0, "checkpoint_writes": 0}
    path = fixture / "campaign_simulation.json"
    publish_no_replace(path, canonical(record) + b"\n")
    return record


def _interactive(args: argparse.Namespace) -> int:
    evidence = {}
    for item in args.evidence:
        rel, sep, expected = item.partition("=")
        require(bool(sep) and rel not in evidence, "EVIDENCE_ARGUMENT_INVALID")
        evidence[rel] = expected
    scope = json.loads(Path(args.scope_json).read_text(encoding="utf-8"))
    target = create_owner_decision_interactive(
        decision_type=args.decision_type, operation=args.operation, scope=scope,
        evidence=evidence, rationale=args.rationale)
    print(json.dumps({"decision_path": str(target), "physical_sha256": sha_file(target),
                      "canonical_sha256": read_json(target)["record_sha256"],
                      "registry_accepted": False, "production_authority_granted": False},
                   sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    record = sub.add_parser("record-owner-decision", help="interactive serializer; does not accept or execute")
    record.add_argument("--decision-type", required=True)
    record.add_argument("--operation", required=True)
    record.add_argument("--scope-json", required=True)
    record.add_argument("--rationale", required=True)
    record.add_argument("--evidence", action="append", default=[], metavar="REPO_PATH=SHA256")
    args = parser.parse_args(argv)
    try:
        if args.command == "record-owner-decision":
            return _interactive(args)
        return 2
    except (RecoveryGovernanceBlocked, OSError, ValueError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
