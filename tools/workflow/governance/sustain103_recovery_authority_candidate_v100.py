"""Read-only authority checks for the isolated June 27 recovery candidate.

This module consumes already recorded human decisions. It never creates an
owner decision or writes the canonical administrative registry. Fixture
lineage checks are available only below a marked isolated fixture root.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from pathlib import Path
from typing import Any

from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as registry

ROOT = registry.ROOT
OWNER = "Tony Greener"
CHARTER = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
DATE = "2023-06-27"
ORIGINAL_ATTEMPT = registry.OLD_ATTEMPT
CONSUMED_ATTEMPT = registry.USED_ATTEMPT
PREFIX_PROOF = "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a"
SOURCE_MAP = "a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4"
EVENTS = ("GATE_OPENED", "GATE_CLOSED", "GATE_DOCUMENTED", "OWNER_DECISION", "MARK_ACCEPTED", "ADVANCE")
NAMESPACE = re.compile(r"s103-j27x2-[0-9a-f]{8}\Z")


def _fail(code: str) -> None:
    raise registry.ReconciliationBlocked(code)


def _utc(value: Any) -> datetime:
    if not isinstance(value, str):
        _fail("OWNER_TIMESTAMP_INVALID")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise registry.ReconciliationBlocked("OWNER_TIMESTAMP_INVALID") from exc
    if parsed.tzinfo is None or parsed.utcoffset().total_seconds() != 0 or parsed > datetime.now(timezone.utc):
        _fail("OWNER_TIMESTAMP_INVALID")
    return parsed


def _human_payload(path: Path, expected_type: str, *, repo: Path,
                   allow_fixture: bool = False) -> tuple[dict[str, Any], str]:
    repo, path = Path(repo).resolve(), Path(path).resolve()
    if repo not in path.parents or path.is_symlink() or not path.is_file():
        _fail("OWNER_DECISION_PATH_INVALID")
    raw = path.read_bytes()
    try:
        record = registry.read(path)
    except Exception as exc:
        raise registry.ReconciliationBlocked("OWNER_DECISION_INVALID") from exc
    if (record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
            record.get("record_version") != "v100" or record.get("decision_type") != expected_type or
            record.get("decision") != "APPROVE" or
            record.get("record_sha256") != registry.digest({**record, "record_sha256": None})):
        _fail("OWNER_DECISION_SCHEMA_OR_DIGEST_INVALID")
    if not isinstance(record.get("decision_id"), str) or not record["decision_id"].strip():
        _fail("OWNER_DECISION_ID_INVALID")
    owner = record.get("owner")
    if (not isinstance(owner, dict) or owner.get("full_identity") != OWNER or
            owner.get("stable_owner_identifier") != OWNER or CHARTER not in str(owner.get("role", ""))):
        _fail("OWNER_IDENTITY_OR_CHARTER_ROLE_INVALID")
    if "owner" not in str(owner.get("authority", "")).lower():
        _fail("OWNER_AUTHORITY_INVALID")
    scope = record.get("scope")
    if not isinstance(scope, dict) or scope.get("fixture_only") is True and not allow_fixture:
        _fail("FIXTURE_DECISION_NOT_PRODUCTION_AUTHORITY")
    if allow_fixture and scope.get("fixture_only") is not True:
        _fail("FIXTURE_RECORD_MARKER_REQUIRED")
    if record.get("decided_at_utc"):
        _utc(record["decided_at_utc"])
    elif record.get("decision_timestamp_utc"):
        _utc(record["decision_timestamp_utc"])
    else:
        _fail("OWNER_TIMESTAMP_MISSING")
    if record.get("supersedes_decision_id"):
        # A successor must be independently reconciled; this reader does not
        # silently treat a superseded decision as active.
        pass
    return record, registry.sha(path)


def verify_accepted_owner_decision(path: Path, expected_type: str, *,
                                   registry_root: Path | None = None,
                                   expected_scope: dict[str, Any] | None = None,
                                   expected_head: str | None = None,
                                   repo: Path = ROOT) -> dict[str, Any]:
    """Verify one human decision against a complete accepted six-event group.

    The exact missing admission-state payload remains an explicit false result
    from the existing reconciliation verifier; it is never treated as a pass.
    """
    repo = Path(repo).resolve()
    registry_root = Path(registry_root or repo / "workflow/governance/decision_registry_v100").resolve()
    if registry_root != repo / "workflow/governance/decision_registry_v100":
        _fail("CANONICAL_AUTHORITY_REGISTRY_REQUIRED")
    verified = registry.legacy_registry(registry_root, repo=repo)
    if (verified.get("event_count") != 78 or verified.get("event_integrity_verified") is not True or
            verified.get("pending_write_count") != 0 or verified.get("production_authority_granted") is not False):
        _fail("ACCEPTED_REGISTRY_INTEGRITY_REQUIRED")
    if expected_head is not None and verified.get("head_sha256") != expected_head:
        _fail("STALE_REGISTRY_HEAD")
    record, physical = _human_payload(path, expected_type, repo=repo)
    relative = Path(path).resolve().relative_to(repo).as_posix()
    events = verified["events"]
    group = [event for event in events if
             event.get("owner_decision_file", {}).get("path") == relative and
             event.get("owner_decision_file", {}).get("sha256") == physical and
             event.get("owner_decision_id") == record["decision_id"]]
    if len(group) != 6 or tuple(event.get("event_type") for event in group) != EVENTS:
        _fail("OWNER_DECISION_NOT_ACCEPTED_AS_COMPLETE_GROUP")
    first = group[0].get("sequence")
    if (not isinstance(first, int) or [event.get("sequence") for event in group] != list(range(first, first + 6)) or
            any(event.get("decision_type") != expected_type or event.get("decision") != "APPROVE" or
                event.get("owner_identity") != OWNER or event.get("stable_owner_identifier") != OWNER or
                event.get("charter_sha256") != CHARTER or
                event.get("owner_decision_record_sha256") != record["record_sha256"] for event in group)):
        _fail("OWNER_DECISION_EVENT_BINDING_INVALID")
    if any(event.get("event_type") == "ADVANCE" for event in events if event.get("sequence", 0) > group[-1]["sequence"]):
        # A later ADVANCE alone is not a revocation; supersession is determined
        # from the later owner record identities below.
        pass
    for later in events:
        ref = later.get("owner_decision_file", {})
        if later.get("event_type") != "OWNER_DECISION" or later.get("sequence", 0) <= group[3]["sequence"]:
            continue
        other_path = (repo / str(ref.get("path", ""))).resolve()
        if repo in other_path.parents and other_path.is_file() and not other_path.is_symlink():
            other = registry.read(other_path)
            if other.get("supersedes_decision_id") == record["decision_id"]:
                _fail("OWNER_DECISION_SUPERSEDED")
    scope = record.get("scope")
    if not isinstance(scope, dict) or scope.get("fixture_only") is True:
        _fail("FIXTURE_DECISION_NOT_PRODUCTION_AUTHORITY")
    for key, value in (expected_scope or {}).items():
        if scope.get(key) != value:
            _fail("OWNER_DECISION_SCOPE_MISMATCH:" + key)
    if expected_type == "SOURCE_QUALIFICATION":
        for field in ("production_authority_granted", "live_production_authorized",
                      "permit_issuance_authorized", "lease_activation_authorized",
                      "worker_launch_authorized", "reconstruction_authorized", "publication_authorized"):
            if scope.get(field) is not False:
                _fail("SOURCE_DECISION_EXECUTION_SCOPE_INVALID:" + field)
    return {"decision": record, "physical_sha256": physical,
            "canonical_sha256": record["record_sha256"], "decision_event_sha256": group[3]["record_sha256"],
            "registry_sequence": verified["event_count"], "registry_head_sha256": verified["head_sha256"],
            "event_integrity_verified": True,
            "historical_payload_verified": False,
            "unresolved_evidence": verified.get("unresolved_evidence", [])}


def validate_owner_authorization_pair(*, permit_path: Path, live_path: Path,
                                      manifest_path: Path, prefix_reference_path: Path,
                                      repo: Path = ROOT, fixture_root: Path | None = None,
                                      allow_fixture: bool = False,
                                      now_epoch: int | None = None) -> dict[str, Any]:
    """Validate separate permit and continuation owner records against a plan.

    Fixture mode is an explicit test boundary: paths must be confined to the
    supplied fixture root, and the result never carries production authority.
    Production mode additionally runs the original v111 manifest validator,
    which independently checks the accepted release, registry, source map,
    exceptional decision, prefix, and continuation scope.
    """
    import time
    from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
    from tools.workflow.historical_replay import sustain103_exceptional_successor_interfaces_v101 as prefix
    from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as v111

    repo = Path(repo).resolve()
    paths = [Path(permit_path).resolve(), Path(live_path).resolve(),
             Path(manifest_path).resolve(), Path(prefix_reference_path).resolve()]
    if any(repo not in path.parents or path.is_symlink() or not path.is_file() for path in paths):
        _fail("OWNER_PAIR_PATH_INVALID")
    permit_path, live_path, manifest_path, prefix_reference_path = paths
    if permit_path == live_path:
        _fail("OWNER_DECISIONS_MUST_BE_SEPARATE")
    if allow_fixture:
        if fixture_root is None:
            _fail("FIXTURE_ROOT_REQUIRED")
        fixture_root = registry.fixture_root(fixture_root)
        if any(not path.is_relative_to(fixture_root) for path in paths):
            _fail("FIXTURE_OWNER_PAIR_OUTSIDE_ROOT")
    elif fixture_root is not None:
        _fail("FIXTURE_ROOT_WITHOUT_FIXTURE_MODE")

    manifest = batch.load_manifest(manifest_path)
    plan = manifest.get("plan", {})
    permit = plan.get("permit", {})
    if (not isinstance(plan, dict) or not isinstance(permit, dict) or
            manifest.get("plan_sha256") != batch.digest(plan) or
            plan.get("dates") != [DATE] or plan.get("limit") != 1 or
            manifest.get("selected_dates") != [DATE] or
            manifest.get("phase") not in ("PREFLIGHT_READY", "PREPARED_NOT_AUTHORIZED") or
            manifest.get("lease") is not None or manifest.get("recovery_executed") is not False):
        _fail("OWNER_PAIR_PLAN_INVALID")
    if (permit.get("dates") != [DATE] or permit.get("max_attempts") != 1 or
            permit.get("retry_dates") != [] or permit.get("prefix_proof_sha256") != PREFIX_PROOF or
            permit.get("effective_source_map_sha256") != SOURCE_MAP or
            permit.get("original_failed_attempt_id") != ORIGINAL_ATTEMPT or
            permit.get("original_attempt_history") != {
                "attempt_id": ORIGINAL_ATTEMPT, "attempts": 1, "max_attempts": 1,
                "retry_dates": [], "state": "FAILED_BLOCKED"}):
        _fail("OWNER_PAIR_PERMIT_SCOPE_INVALID")
    now = int(time.time()) if now_epoch is None else int(now_epoch)
    expiry = permit.get("expires_epoch")
    if type(expiry) is not int or expiry <= now:
        _fail("OWNER_PAIR_PERMIT_EXPIRED")
    prefix_result = prefix.verify_prefix_reference(
        prefix_reference_path, source_pins=permit.get("historical_source_bindings"))
    prefix_record = prefix_result.get("prefix_reference", {})
    if (prefix_result.get("sha256") != permit.get("prefix_reference_sha256") or
            prefix_record.get("accepted_date_count") != 443 or
            prefix_record.get("proof_sha256") != PREFIX_PROOF or
            prefix_record.get("successor_lease_owns_prefix") is not False or
            prefix_record.get("successor_accounting_includes_prefix") is not False or
            prefix_record.get("successor_checkpoint_contains_prefix") is not False):
        _fail("OWNER_PAIR_PREFIX_BINDING_INVALID")

    accepted_registry = registry.legacy_registry(
        repo / "workflow/governance/decision_registry_v100", repo=repo)
    source_path = (repo / "artifacts/current_run/sustain103_v112_source_qualification_v100/"
                   "owner_source_qualification_v112_v2.json")
    source_acceptance = verify_accepted_owner_decision(
        source_path, "SOURCE_QUALIFICATION", repo=repo,
        expected_scope={"release_id": "sustain103-june27-successor-runtime-v112",
                        "release_number": 112, "release_package_sha256":
                        "6d8902397246a6575f8318e5c48719998f86987b4a4f925a57e6353f1b4336af",
                        "effective_historical_source_map_sha256": SOURCE_MAP})
    accepted_source_scope = source_acceptance["decision"]["scope"]
    source_evidence = accepted_source_scope.get("evidence_sha256", {})
    manifest_ref = source_evidence.get("release_manifest", {})
    release_manifest_path = (repo / str(manifest_ref.get("path", ""))).resolve()
    if (repo not in release_manifest_path.parents or release_manifest_path.is_symlink() or
            not release_manifest_path.is_file() or registry.sha(release_manifest_path) !=
            manifest_ref.get("sha256")):
        _fail("ACCEPTED_RELEASE_MANIFEST_INVALID")
    release_manifest = registry.read(release_manifest_path)
    runtime_sources = release_manifest.get("runtime_sources", {})
    if (release_manifest.get("release_id") != accepted_source_scope["release_id"] or
            release_manifest.get("release_number") != 112 or not isinstance(runtime_sources, dict)):
        _fail("ACCEPTED_RELEASE_SOURCE_MAP_INVALID")
    if any(not isinstance(path, str) or not isinstance(value, str) or
           registry.sha(repo / path) != value for path, value in runtime_sources.items()):
        _fail("ACCEPTED_RELEASE_SOURCE_HASH_MISMATCH")
    runtime_release = {"release_id": accepted_source_scope["release_id"],
        "release_number": accepted_source_scope["release_number"],
        "release_package_sha256": accepted_source_scope["release_package_sha256"],
        "effective_source_map_sha256": accepted_source_scope["effective_historical_source_map_sha256"]}
    expected_source_hashes = {
        "accepted_release_package:sustain103-june27-successor-runtime-v112.zip":
            accepted_source_scope["release_package_sha256"],
        "effective_source_map": SOURCE_MAP,
        "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v112.py":
            runtime_sources.get("tools/workflow/historical_replay/sustain103_june27_one_date_successor_v112.py"),
    }
    if any(value is None for value in expected_source_hashes.values()):
        _fail("ACCEPTED_RELEASE_SOURCE_BINDING_MISSING")

    permit_decision, permit_physical = _human_payload(
        permit_path, "PERMIT_ISSUANCE", repo=repo, allow_fixture=allow_fixture)
    live_decision, live_physical = _human_payload(
        live_path, "LIVE_PRODUCTION_CONTINUATION", repo=repo, allow_fixture=allow_fixture)
    for decision in (permit_decision, live_decision):
        if (not isinstance(decision.get("validation"), dict) or
                not isinstance(decision.get("rationale"), str) or
                not decision["rationale"].strip() or "supersedes_decision_id" not in decision):
            _fail("OWNER_PAIR_RECORD_SCHEMA_INVALID")
    if permit_decision["decision_id"] == live_decision["decision_id"]:
        _fail("OWNER_DECISION_ID_COLLISION")
    if any(decision.get("supersedes_decision_id") is not None
           for decision in (permit_decision, live_decision)):
        _fail("OWNER_PAIR_CONFLICTING_DECISION")
    permit_scope, live_scope = permit_decision.get("scope"), live_decision.get("scope")
    if not isinstance(permit_scope, dict) or not isinstance(live_scope, dict):
        _fail("OWNER_PAIR_SCOPE_INVALID")

    prefix_physical = registry.sha(prefix_reference_path)
    shared = {
        "scope_class": "LIVE_PRODUCTION_ONLY", "dates": [DATE], "max_dates": 1,
        "hard_stop_before": "2023-06-28", "plan_sha256": manifest["plan_sha256"],
        "permit_sha256": batch.digest(permit), "permit_descriptor_sha256": batch.digest(permit),
        "permit_descriptor_expires_epoch": expiry,
        "prefix_reference_sha256": prefix_result["sha256"],
        "prefix_reference_file_sha256": prefix_physical,
        "accepted_prefix_count": 443, "prefix_proof_sha256": PREFIX_PROOF,
        "source_binding_count": permit.get("source_binding_count"),
        "source_bindings_sha256": permit.get("source_bindings_sha256"),
        "exception_attempt_id": permit.get("exception_attempt_id"),
        "exceptional_decision_event_sha256": permit.get("exceptional_decision_event_sha256"),
        "exceptional_owner_decision_sha256": permit.get("exceptional_owner_decision_sha256"),
        "original_failed_attempt_id": ORIGINAL_ATTEMPT,
        "original_failed_lease_id": permit.get("original_failed_lease_id"),
        "original_attempt_history": {
            "attempt_id": ORIGINAL_ATTEMPT, "attempts": 1, "max_attempts": 1,
            "retry_dates": [], "state": "FAILED_BLOCKED"},
        "effective_source_map_sha256": SOURCE_MAP,
        "registry_sequence": accepted_registry["event_count"],
        "registry_head_sha256": accepted_registry["head_sha256"],
        "runtime_release": runtime_release,
    }
    for scope in (permit_scope, live_scope):
        if scope.get("fixture_only") is not allow_fixture:
            _fail("FIXTURE_AUTHORITY_MISMATCH")
        for key, expected in shared.items():
            if scope.get(key) != expected:
                _fail("OWNER_PAIR_BINDING_MISMATCH:" + key)
        bound_prefix = Path(str(scope.get("prefix_reference_path", ""))).resolve()
        if bound_prefix != prefix_reference_path:
            _fail("OWNER_PAIR_BINDING_MISMATCH:prefix_reference_path")
        if scope.get("source_sha256") != expected_source_hashes:
            _fail("OWNER_PAIR_BINDING_MISMATCH:source_sha256")
        descriptor = scope.get("permit_descriptor")
        if (not isinstance(descriptor, dict) or batch.digest(descriptor) != batch.digest(permit) or
                scope.get("permit_descriptor_expires_at_utc") !=
                datetime.fromtimestamp(expiry, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")):
            _fail("OWNER_PAIR_PERMIT_DESCRIPTOR_MISMATCH")
        listed = {Path(str(item)).as_posix() for item in scope.get("artifact_paths", [])}
        if (manifest_path.relative_to(repo).as_posix() not in listed or
                prefix_reference_path.relative_to(repo).as_posix() not in listed):
            _fail("OWNER_PAIR_ARTIFACT_SCOPE_INVALID")
        for row in scope.get("evidence", []):
            if (not isinstance(row, dict) or not isinstance(row.get("path"), str) or
                    not isinstance(row.get("sha256"), str)):
                _fail("OWNER_PAIR_EVIDENCE_INVALID")
            evidence_path = (repo / row["path"]).resolve()
            if (repo not in evidence_path.parents or evidence_path.is_symlink() or
                    not evidence_path.is_file() or registry.sha(evidence_path) != row["sha256"]):
                _fail("OWNER_PAIR_EVIDENCE_HASH_MISMATCH")
        for field in ("phase_journal_activation_authorized", "june28_or_later_authorized",
                      "stage14_authorized", "lease_activation_authorized"):
            if scope.get(field) is not False:
                _fail("OWNER_PAIR_SCOPE_EXPANDED:" + field)
        if allow_fixture:
            if any(scope.get(field) is not False for field in (
                    "production_authority_granted", "live_production_authorized",
                    "permit_issuance_authorized")):
                _fail("FIXTURE_AUTHORITY_FLAG_INVALID")
        elif (scope.get("production_authority_granted") is not (scope is live_scope) or
                (scope is permit_scope and scope.get("permit_issuance_authorized") is not True) or
                (scope is live_scope and scope.get("permit_issuance_authorized", False) is not False) or
                scope.get("live_production_authorized", False) is not (scope is live_scope)):
            _fail("OWNER_PAIR_AUTHORITY_FLAGS_INVALID")
    if (live_scope.get("permit_issuance_decision_path") !=
            permit_path.relative_to(repo).as_posix() or
            live_scope.get("permit_issuance_decision_sha256") != permit_physical):
        _fail("PERMIT_TO_LIVE_PHYSICAL_BINDING_INVALID")
    if permit_scope.get("operation") != "ISSUE_PREPARED_SUCCESSOR_PERMIT_FOR_JUNE27_CANARY" or \
            live_scope.get("operation") != "RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY":
        _fail("OWNER_PAIR_OPERATION_INVALID")

    # Fixture records exercise the production record shape only. They are not
    # promoted to accepted decisions and cannot pass this production validator.
    if allow_fixture:
        return {"decision": "FIXTURE_OWNER_PAIR_VALIDATED", "fixture_only": True,
                "production_authority_granted": False,
                "permit_physical_sha256": permit_physical,
                "live_physical_sha256": live_physical,
                "permit_canonical_sha256": permit_decision["record_sha256"],
                "live_canonical_sha256": live_decision["record_sha256"],
                "selected_dates": [DATE], "hard_stop_before": "2023-06-28",
                "historical_payload_verified": False}

    # The existing validator remains authoritative for the complete real
    # release, registry, source, prefix, exceptional-event, and live-scope path.
    validation = v111.validate_one_date_manifest(
        manifest_path=manifest_path, plan_sha256=manifest["plan_sha256"],
        authorization_path=live_path,
        registry_root=Path(permit.get("governance_context", {}).get("registry_root", "")),
        prefix_reference_path=prefix_reference_path, repo=repo)
    return {"decision": "OWNER_PAIR_AND_PRODUCTION_CONTEXT_VALIDATED",
            "fixture_only": False, "production_authority_granted": True,
            "permit_physical_sha256": permit_physical, "live_physical_sha256": live_physical,
            "permit_canonical_sha256": permit_decision["record_sha256"],
            "live_canonical_sha256": live_decision["record_sha256"],
            "selected_dates": [DATE], "hard_stop_before": "2023-06-28",
            "validation": validation, "historical_payload_verified": False}


def validate_fresh_lineage_scope(scope: dict[str, Any], *, batch_id: str,
                                 parent_attempt_ids: list[str],
                                 source_decision_sha256: str,
                                 policy_decision_sha256: str,
                                 expected_source_set_sha256: str,
                                 allow_fixture: bool = False) -> dict[str, Any]:
    """Validate a proposed sequence-2 authorization scope; grant no authority."""
    if (not isinstance(scope, dict) or
            allow_fixture and (scope.get("fixture_only") is not True or
                               scope.get("production_authority_granted") is not False) or
            not allow_fixture and (scope.get("fixture_only") is not False or
                                    scope.get("production_authority_granted") is not False)):
        _fail("FRESH_LINEAGE_SCOPE_INVALID")
    attempt = scope.get("exception_attempt_id")
    if (not NAMESPACE.fullmatch(batch_id) or scope.get("batch_id") != batch_id or
            scope.get("historical_date") != DATE or scope.get("dates") != [DATE] or
            scope.get("hard_stop_after_date") != DATE or scope.get("forbidden_next_date") != "2023-06-28" or
            scope.get("exception_attempt_sequence") != 2 or scope.get("lineage_sequence") != 2 or
            scope.get("parent_attempt_ids") != parent_attempt_ids or
            parent_attempt_ids != [ORIGINAL_ATTEMPT, CONSUMED_ATTEMPT] or
            scope.get("original_failed_attempt_id") != ORIGINAL_ATTEMPT or
            scope.get("failed_attempt_id") != ORIGINAL_ATTEMPT or
            scope.get("failed_phase") != "UNKNOWN_PHASE" or
            scope.get("ordinary_attempt_count") != 1 or
            not registry.UUID.fullmatch(str(attempt or "")) or attempt in parent_attempt_ids or
            scope.get("max_attempts") != 1 or scope.get("retry_dates") != [] or
            scope.get("original_attempt_reclassified") is not False or
            scope.get("production_authority_granted") is not False or
            scope.get("execution_authority_granted") is not False or
            scope.get("permit_issued") is not False or scope.get("successor_lease_created") is not False or
            scope.get("source_qualification_decision_sha256") != source_decision_sha256 or
            scope.get("policy_decision_sha256") != policy_decision_sha256 or
            scope.get("runtime_source_set_sha256") != expected_source_set_sha256 or
            scope.get("accepted_prefix_proof_sha256") != PREFIX_PROOF or
            scope.get("effective_source_map_sha256") != SOURCE_MAP):
        _fail("FRESH_LINEAGE_SCOPE_MISMATCH")
    return {"batch_id": batch_id, "attempt_id": attempt, "lineage_sequence": 2,
            "parent_attempt_ids": list(parent_attempt_ids), "dates": [DATE],
            "hard_stop_before": "2023-06-28", "max_attempts": 1, "retry_dates": [],
            "historical_payload_verified": False, "production_authority_granted": False}


def verify_fresh_lineage_decision(*, exception_decision_path: Path,
                                  source_decision_path: Path,
                                  policy_decision_path: Path,
                                  batch_id: str, parent_attempt_ids: list[str],
                                  expected_source_set_sha256: str,
                                  expected_registry_head: str | None = None,
                                  repo: Path = ROOT) -> dict[str, Any]:
    """Require a separately accepted, non-fixture decision for a fresh lineage.

    The currently accepted June 27 decision binds the consumed v112 attempt;
    this function deliberately rejects it for a different attempt ID.
    """
    source = verify_accepted_owner_decision(
        source_decision_path, "SOURCE_QUALIFICATION", repo=repo,
        expected_head=expected_registry_head)
    policy = verify_accepted_owner_decision(
        policy_decision_path, "POLICY_ACCEPTANCE", repo=repo,
        expected_head=expected_registry_head)
    exception = verify_accepted_owner_decision(
        exception_decision_path, "EXCEPTIONAL_ATTEMPT_AUTHORIZATION", repo=repo,
        expected_head=expected_registry_head)
    policy_scope = policy["decision"].get("scope", {})
    policy_authority_fields = ("production_authority_granted", "live_production_authorized",
        "permit_issuance_authorized", "lease_activation_authorized", "worker_launch_authorized",
        "reconstruction_authorized", "publication_authorized", "continuation_authorized",
        "execution_authority_granted")
    if (policy_scope.get("production_authority_granted") is not False or
            any(policy_scope.get(field) is True for field in policy_authority_fields)):
        _fail("POLICY_DECISION_CANNOT_GRANT_EXECUTION_AUTHORITY")
    scope = exception["decision"].get("scope", {})
    lineage = validate_fresh_lineage_scope(
        scope, batch_id=batch_id, parent_attempt_ids=parent_attempt_ids,
        source_decision_sha256=source["canonical_sha256"],
        policy_decision_sha256=policy["canonical_sha256"],
        expected_source_set_sha256=expected_source_set_sha256)
    if (scope.get("prior_decision_sha256") != source["canonical_sha256"] or
            scope.get("execution_authority_granted") is not False or
            scope.get("permit_issued") is not False or
            scope.get("successor_lease_created") is not False or
            exception["historical_payload_verified"] is not False):
        _fail("FRESH_LINEAGE_DECISION_AUTHORITY_INVALID")
    return {"decision": "FRESH_LINEAGE_AUTHORIZATION_ACCEPTED",
            "exception_decision": exception, "source_decision": source,
            "policy_decision": policy, "lineage": lineage,
            "historical_payload_verified": False,
            "production_execution_authorized": False}
