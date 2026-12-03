"""Owner-operated POLICY_ACCEPTANCE then SOURCE_QUALIFICATION session.

The owner record, not the blocked legacy registry, is the policy bootstrap
authority. This module only serializes direct human choices and invokes the
append-only successor registry. It never grants execution authority.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
from typing import Any, Callable
from zipfile import BadZipFile, ZipFile

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as base
from tools.workflow.governance import signalforge_streamlined_successor_registry_v100 as registry

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RELEASE_DIR = ROOT / "artifacts/current_run/signalforge_streamlined_recovery_release_v103"
OWNER_LOCK = ROOT / "artifacts/current_run/sustain103_streamlined_recovery_v100/.owner_acceptance_v101.lock"


class OwnerAcceptanceBlocked(RuntimeError):
    pass


def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise OwnerAcceptanceBlocked(reason)


def _json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_bytes())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise OwnerAcceptanceBlocked("RELEASE_EVIDENCE_JSON_INVALID:" + str(path)) from exc
    _require(isinstance(value, dict), "RELEASE_EVIDENCE_OBJECT_REQUIRED")
    return value


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _safe_relative(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    _require(value and not path.is_absolute() and ".." not in path.parts and "\\" not in value,
             "RELEASE_PATH_INVALID")
    return path


def _verify_accepted_v112_anchor(repo: Path, inventory: dict[str, Any]) -> None:
    """Bind inherited v112 dependencies to their exact accepted registry lifecycle.

    The standard v107 verifier cannot complete while the already declared
    historical admission-state payload is unavailable. The gap-aware legacy
    verifier still checks the exact 1-78 event prefix and its event hashes; this
    function then verifies the v112 owner record digest, its 53 pinned sources,
    and the matching OWNER_DECISION -> MARK_ACCEPTED -> ADVANCE references.
    It never treats the missing payload as recovered.
    """
    repo = Path(repo).resolve()
    registry_root = repo / "workflow/governance/decision_registry_v100"
    state = base.verify_base(registry_root, repo=repo)
    accepted = inventory.get("accepted_v112_decision")
    _require(isinstance(accepted, dict) and
             state.get("event_count") == accepted.get("registry_sequence") == base.BASE_SEQUENCE and
             state.get("head_sha256") == accepted.get("registry_head_sha256") == base.BASE_HEAD and
             state.get("base_files_sha256") == base.BASE_FILES_SHA256 and
             not state.get("pending_paths"), "V112_ACCEPTED_REGISTRY_PREDECESSOR_INVALID")
    record_rel = str(accepted.get("path", ""))
    _safe_relative(record_rel)
    record_path = (repo / Path(record_rel)).resolve()
    _require(record_path.is_relative_to(repo) and record_path.is_file() and
             not record_path.is_symlink(), "V112_OWNER_RECORD_MISSING")
    record = _json(record_path)
    canonical_digest = base.digest({**record, "record_sha256": None})
    _require(record.get("record_type") == "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" and
             record.get("decision_type") == "SOURCE_QUALIFICATION" and
             record.get("decision") == "APPROVE" and
             record.get("record_sha256") == canonical_digest == accepted.get("canonical_record_sha256") and
             _sha(record_path) == accepted.get("physical_sha256"),
             "V112_OWNER_RECORD_IDENTITY_INVALID")
    adoption = base.verify_adopted_owner(repo)
    owner = adoption["owner"]["full_identity"]
    _require(record.get("owner", {}).get("full_identity") == owner and
             record.get("owner", {}).get("stable_owner_identifier") == owner and
             record.get("scope", {}).get("fixture_only") is False and
             record.get("scope", {}).get("production_authority_granted") is False,
             "V112_OWNER_RECORD_AUTHORITY_INVALID")
    accepted_source_map = {
        row["path"]: row["sha256"] for row in inventory.get("sources", [])
        if row.get("classification") == "ACCEPTED_V112_DEPENDENCY"
    }
    scope = record["scope"]
    _require(len(accepted_source_map) == 53 and scope.get("source_sha256") == accepted_source_map and
             scope.get("release_package_sha256") == accepted.get("release_package_sha256") and
             scope.get("source_inventory_sha256") == accepted.get("source_inventory_sha256") and
             scope.get("permit_issuance_authorized") is False and
             scope.get("lease_activation_authorized") is False and
             scope.get("worker_launch_authorized") is False and
             scope.get("reconstruction_authorized") is False and
             scope.get("publication_authorized") is False and
             scope.get("live_production_authorized") is False and
             scope.get("continuation_authorized") is False,
             "V112_OWNER_RECORD_SCOPE_INVALID")
    rows = v102._event_files(registry_root)
    lifecycle = []
    for sequence, _, path in rows:
        event = _json(path)
        if event.get("event_type") == "OWNER_DECISION" and \
                event.get("owner_decision_id") == record.get("decision_id"):
            lifecycle = [event]
            for next_sequence, _, next_path in rows[sequence:sequence + 2]:
                lifecycle.append(_json(next_path))
            break
    _require(len(lifecycle) == 3 and
             [event.get("event_type") for event in lifecycle] ==
             ["OWNER_DECISION", "MARK_ACCEPTED", "ADVANCE"] and
             all(event.get("decision_type") == "SOURCE_QUALIFICATION" and
                 event.get("decision") == "APPROVE" and
                 event.get("owner_identity") == owner and
                 event.get("owner_decision_id") == record.get("decision_id") and
                 event.get("owner_decision_record_sha256") == record.get("record_sha256") and
                 event.get("owner_decision_file") == {
                     "path": record_rel, "sha256": accepted.get("physical_sha256")}
                 for event in lifecycle) and
             lifecycle[-1].get("record_sha256") == accepted.get("registry_head_sha256") and
             lifecycle[-1].get("next_admin_gate") == scope.get("next_admin_gate"),
             "V112_ACCEPTED_DECISION_LIFECYCLE_INVALID")


@dataclass(frozen=True)
class ReleaseEvidence:
    release_dir: Path
    zip_path: Path
    zip_sha256: str
    release_manifest: dict[str, Any]
    release_manifest_sha256: str
    source_inventory: dict[str, Any]
    source_inventory_sha256: str
    source_inventory_physical_sha256: str
    source_map: dict[str, str]
    validation_report_sha256: str
    technical_review_sha256: str
    amendment_path: str
    evidence_hashes: dict[str, str]


def verify_release(release_dir: Path, *, repo: Path = ROOT) -> ReleaseEvidence:
    """Verify a frozen release package before presenting its scope to the owner."""
    repo = Path(repo).resolve()
    release_dir = Path(release_dir).resolve()
    _require(release_dir.is_relative_to(repo) and not release_dir.is_symlink(),
             "RELEASE_DIRECTORY_OUTSIDE_REPOSITORY")
    manifest_path = release_dir / "release_manifest.json"
    inventory_path = release_dir / "source_inventory.json"
    report_path = release_dir / "validation_report.json"
    review_path = release_dir / "independent_technical_review.md"
    freeze_path = release_dir / "freeze_record.json"
    manifest = _json(manifest_path)
    inventory = _json(inventory_path)
    freeze = _json(freeze_path)
    _require(manifest.get("record_type") == "SIGNALFORGE_STREAMLINED_RECOVERY_RELEASE_MANIFEST_V100" and
             manifest.get("release_manifest_sha256") == base.digest(
                 {**manifest, "release_manifest_sha256": None}),
             "RELEASE_MANIFEST_DIGEST_INVALID")
    _require(inventory.get("record_type") == "SIGNALFORGE_STREAMLINED_RECOVERY_COMPLETE_SOURCE_INVENTORY_V100" and
             inventory.get("source_inventory_sha256") == base.digest(
                 {**inventory, "source_inventory_sha256": None}),
             "SOURCE_INVENTORY_DIGEST_INVALID")
    _require(freeze.get("record_type") == "SIGNALFORGE_STREAMLINED_RECOVERY_FREEZE_RECORD_V100" and
             freeze.get("freeze_record_sha256") == base.digest(
                 {**freeze, "freeze_record_sha256": None}),
             "FREEZE_RECORD_DIGEST_INVALID")
    archive_value = str(freeze.get("archive_path", ""))
    _safe_relative(archive_value)
    zip_path = (repo / Path(archive_value)).resolve()
    _require(zip_path.is_relative_to(release_dir) and zip_path.is_file() and not zip_path.is_symlink(),
             "RELEASE_ARCHIVE_PATH_INVALID")
    _require(_sha(zip_path) == freeze.get("archive_sha256"), "RELEASE_ZIP_HASH_MISMATCH")
    inventory_physical = _sha(inventory_path)
    _require(inventory_physical == freeze.get("source_inventory_physical_sha256") and
             inventory_physical == manifest.get("source_inventory_sha256"),
             "SOURCE_INVENTORY_PHYSICAL_HASH_MISMATCH")
    report_sha, review_sha = _sha(report_path), _sha(review_path)
    _require(report_sha == freeze.get("validation_report_physical_sha256") and
             report_sha == manifest.get("validation_report_sha256"),
             "VALIDATION_REPORT_HASH_MISMATCH")
    review_item = next((x for x in manifest.get("review_artifacts", [])
                        if x.get("path") == "independent_technical_review.md"), None)
    _require(review_item is not None and review_item.get("sha256") == review_sha,
             "TECHNICAL_REVIEW_HASH_MISMATCH")
    rows = inventory.get("sources")
    _require(isinstance(rows, list) and len(rows) == inventory.get("source_identity_count") and
             len(rows) == manifest.get("source_identity_count") and
             len({x.get("path") for x in rows}) == len(rows), "SOURCE_INVENTORY_SHAPE_INVALID")
    source_map: dict[str, str] = {}
    for row in rows:
        relative = str(row.get("path", "")); _safe_relative(relative)
        expected = row.get("sha256")
        target = (repo / Path(relative)).resolve()
        _require(target.is_relative_to(repo) and target.is_file() and not target.is_symlink() and
                 _sha(target) == expected, "INSTALLED_SOURCE_HASH_MISMATCH:" + relative)
        source_map[relative] = expected
    payload_rows = manifest.get("payload")
    _require(isinstance(payload_rows, list) and len(payload_rows) == len(source_map),
             "RELEASE_PAYLOAD_INVENTORY_COUNT_MISMATCH")
    payload_map = {}
    for row in payload_rows:
        relative = str(row.get("source_path", "")); _safe_relative(relative)
        _require(relative not in payload_map and row.get("sha256") == source_map.get(relative),
                 "RELEASE_PAYLOAD_SOURCE_MAP_MISMATCH")
        payload_map[relative] = row.get("sha256")
    _require(payload_map == source_map, "RELEASE_PAYLOAD_SOURCE_INVENTORY_MISMATCH")
    try:
        with ZipFile(zip_path) as archive:
            names = archive.namelist()
            _require(len(names) == len(set(names)) and
                     not any(PurePosixPath(n).is_absolute() or ".." in PurePosixPath(n).parts
                             for n in names), "RELEASE_ARCHIVE_PATH_INVALID")
            for row in payload_rows:
                archive_name = str(row.get("path", "")); _safe_relative(archive_name)
                _require(archive_name in names and hashlib.sha256(archive.read(archive_name)).hexdigest() ==
                         row.get("sha256"), "RELEASE_ARCHIVE_PAYLOAD_HASH_MISMATCH:" + archive_name)
            for row in manifest.get("review_artifacts", []):
                relative = str(row.get("path", "")); _safe_relative(relative)
                path = release_dir / Path(relative)
                _require(path.is_file() and _sha(path) == row.get("sha256"),
                         "RELEASE_REVIEW_EVIDENCE_HASH_MISMATCH:" + relative)
                _require(relative in names and hashlib.sha256(archive.read(relative)).hexdigest() ==
                         row.get("sha256"), "RELEASE_ARCHIVE_REVIEW_HASH_MISMATCH:" + relative)
    except (OSError, BadZipFile, KeyError) as exc:
        raise OwnerAcceptanceBlocked("RELEASE_ARCHIVE_INVALID") from exc
    amendment = "docs/governance/signalforge_streamlined_recovery_amendment_candidate_v100.md"
    _require(amendment in source_map, "POLICY_AMENDMENT_NOT_IN_RELEASE")
    evidence = dict(source_map)
    for path in (zip_path, manifest_path, inventory_path, report_path, review_path,
                 freeze_path, release_dir / "owner_review_guide.md"):
        relative = path.resolve().relative_to(repo).as_posix()
        evidence[relative] = _sha(path)
    # Evidence needed to prove the exact predecessor and accepted charter
    # identity is bound independently of the candidate payload.
    for relative in (base.ADOPTION_PATH,
                     "docs/recovery/signalforge_single_owner_governance_charter_v100.md",
                     "artifacts/current_run/sustain103_v112_source_qualification_v100/owner_source_qualification_v112_v2.json"):
        relative_text = str(relative)
        target = repo / relative_text
        _require(target.is_file() and not target.is_symlink(),
                 "OWNER_PREDECESSOR_EVIDENCE_MISSING:" + relative_text)
        evidence[relative_text] = _sha(target)
    _require(inventory.get("accepted_v112_decision", {}).get("registry_sequence") == base.BASE_SEQUENCE and
             inventory.get("accepted_v112_decision", {}).get("registry_head_sha256") == base.BASE_HEAD,
             "RELEASE_PREDECESSOR_BINDING_INVALID")
    _verify_accepted_v112_anchor(repo, inventory)
    return ReleaseEvidence(release_dir, zip_path, _sha(zip_path), manifest,
        manifest["release_manifest_sha256"], inventory, inventory["source_inventory_sha256"],
        inventory_physical, source_map, report_sha, review_sha, amendment, evidence)


def build_scopes(evidence: ReleaseEvidence) -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
    source_set_digest = base.digest(evidence.source_map)
    amendment_hash = evidence.source_map[evidence.amendment_path]
    common = {"scope_class": "ADMINISTRATIVE_ONLY", "base_sequence": base.BASE_SEQUENCE,
              "base_head": base.BASE_HEAD, "base_files_sha256": base.BASE_FILES_SHA256,
              "historical_payload_verified": False,
              "historical_gap": {"path": base.GAP_PATH,
                  "expected_sha256": base.GAP_EXPECTED_SHA256,
                  "current_sha256": base.GAP_CURRENT_SHA256,
                  "status": "UNRECOVERED_UNVERIFIED"},
              "runtime_sources": evidence.source_map,
              "runtime_source_set_sha256": source_set_digest,
              "release_sha256": evidence.zip_sha256,
              "permit_issuance_authorized": False,
              "lease_activation_authorized": False,
              "worker_authorized": False,
              "reconstruction_authorized": False,
              "publication_authorized": False,
              "live_production_authorized": False,
              "production_authority_granted": False,
              "campaign_authority_granted": False,
              "continuation_authorized": False}
    policy_scope = {**common, "policy_sha256": amendment_hash}
    source_scope = {**common,
        "source_inventory_sha256": evidence.source_inventory_physical_sha256,
        "release_manifest_sha256": _sha(evidence.release_dir / "release_manifest.json"),
        "validation_report_sha256": evidence.validation_report_sha256,
        "technical_review_sha256": evidence.technical_review_sha256}
    return policy_scope, source_scope, evidence.evidence_hashes


@contextmanager
def _session_lock(path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = v102._lock(path)
    try:
        yield
    finally:
        v102._unlock(stream)


def _existing_decision(owner_dir: Path, decision_type: str, scope: dict[str, Any], *,
                       fixture: Path | None, repo: Path) -> Path | None:
    if not owner_dir.exists():
        return None
    matched = []
    for path in sorted(owner_dir.glob("*.json")):
        if fixture is not None:
            try:
                record = base.verify_fixture_owner_decision(path, fixture=fixture,
                                                            decision_type=decision_type)
            except base.RecoveryGovernanceBlocked:
                continue
        else:
            try:
                record = base.validate_production_owner_decision(path, decision_type, repo=repo)
            except base.RecoveryGovernanceBlocked:
                continue
        if record.get("scope", {}).get("operation") == f"{decision_type}:{scope.get('release_sha256')}" and \
                all(record["scope"].get(k) == v for k, v in scope.items()):
            matched.append(path)
    _require(len(matched) <= 1, "DUPLICATE_OWNER_DECISION_CONFLICT")
    return matched[0] if matched else None


def _record_decision(*, decision_type: str, scope: dict[str, Any], evidence: dict[str, str],
                     rationale: str, fixture: Path | None, input_fn: Callable[[str], str],
                     repo: Path) -> Path:
    return base.create_owner_decision_interactive(
        decision_type=decision_type,
        operation=f"{decision_type}:{scope.get('release_sha256')}",
        scope=scope, evidence=evidence, rationale=rationale,
        repo=repo, input_fn=input_fn, fixture_root_path=fixture)


def _decision_hashes(path: Path) -> dict[str, str]:
    record = _json(path)
    return {"path": str(Path(path).resolve()), "physical_sha256": _sha(path),
            "canonical_sha256": str(record.get("record_sha256", ""))}


def _fixture_statement(authority: registry.IsolatedTestTrustRoot, owner_path: Path,
                       decision_type: str) -> Path:
    """Domain-separate serialized fixture choices from production authority."""
    owner = base.verify_fixture_owner_decision(owner_path, fixture=owner_path.parents[1],
                                                decision_type=decision_type)
    scope = dict(owner["scope"])
    scope["fixture_owner_decision_ref"] = {
        "path": str(owner_path.resolve()), "physical_sha256": _sha(owner_path),
        "record_sha256": owner["record_sha256"]}
    statements = authority.root / "authority_statements"
    for candidate in sorted(statements.glob("*.json")) if statements.exists() else ():
        try:
            record = registry.read_object(candidate)
            if record.get("decision_type") == decision_type and record.get("scope") == scope:
                authority.verify_statement(candidate, decision_type, scope)
                return candidate
        except registry.SuccessorRegistryBlocked:
            continue
    return authority.authorize_test_scope(decision_type, scope)


def run_acceptance_session(*, release: ReleaseEvidence, policy_scope: dict[str, Any],
                           source_scope: dict[str, Any], evidence_hashes: dict[str, str],
                           source_registry: Path, successor_registry: Path,
                           authority: Any, repo: Path = ROOT,
                           input_fn: Callable[[str], str] = input,
                           rationale_fn: Callable[[str], str] | None = None,
                           decision_fixture_root: Path | None = None) -> dict[str, Any]:
    """Prompt for two separate decisions and append only explicit approvals."""
    repo = Path(repo).resolve()
    fixture_authority = isinstance(authority, registry.IsolatedTestTrustRoot)
    fixture = Path(decision_fixture_root).resolve() if fixture_authority and decision_fixture_root else None
    if fixture_authority:
        _require(fixture is not None, "ISOLATED_OWNER_DECISION_ROOT_REQUIRED")
        base.fixture_root(fixture)
    if fixture is None:
        _require(isinstance(authority, registry.OwnerAuthority) and
                 Path(successor_registry).resolve() == registry.CANONICAL_ROOT.resolve(),
                 "CANONICAL_OWNER_AUTHORITY_REQUIRED")
    else:
        _require(Path(successor_registry).resolve().is_relative_to(authority.root.resolve()),
                 "FIXTURE_SUCCESSOR_OUTSIDE_ROOT")
    _require(policy_scope.get("release_sha256") == release.zip_sha256 and
             source_scope.get("release_sha256") == release.zip_sha256 and
             policy_scope.get("runtime_sources") == source_scope.get("runtime_sources") == release.source_map,
             "OWNER_SCOPE_RELEASE_BINDING_MISMATCH")
    owner_dir = ((fixture / "owner_decisions") if fixture_authority else
                 repo / "artifacts/current_run/sustain103_streamlined_recovery_v100/owner_decisions")
    lock_path = (fixture / ".owner_acceptance_session.lock" if fixture_authority else OWNER_LOCK)
    reason_fn = rationale_fn or (lambda kind: input_fn(f"Rationale for {kind}: ").strip())
    with _session_lock(lock_path):
        base.verify_base(source_registry, repo=repo)
        policy_path = _existing_decision(owner_dir, "POLICY_ACCEPTANCE", policy_scope,
                                         fixture=fixture, repo=repo)
        if policy_path is None:
            policy_path = _record_decision(decision_type="POLICY_ACCEPTANCE", scope=policy_scope,
                evidence=evidence_hashes, rationale=reason_fn("POLICY_ACCEPTANCE"),
                fixture=fixture, input_fn=input_fn, repo=repo)
        if fixture is not None:
            policy = base.verify_fixture_owner_decision(policy_path, fixture=fixture,
                                                        decision_type="POLICY_ACCEPTANCE")
        else:
            policy = base.validate_production_owner_decision(policy_path, "POLICY_ACCEPTANCE",
                                                              repo=repo)
        if policy.get("decision") == "REJECT":
            return {"decision": "POLICY_REJECTED", "policy_decision": _decision_hashes(policy_path),
                    "registry_changed": False, "production_authority_granted": False}
        policy_authority_path = (_fixture_statement(authority, policy_path, "POLICY_ACCEPTANCE")
                                 if fixture_authority else policy_path)
        state = registry.bootstrap_successor_registry(source_registry, successor_registry,
            policy_path=policy_authority_path, authority=authority, repo=repo)
        _require(state.get("accepted_policy") is True,
                 "POLICY_ACCEPTANCE_LIFECYCLE_INVALID")
        source_path = _existing_decision(owner_dir, "SOURCE_QUALIFICATION", source_scope,
                                         fixture=fixture, repo=repo)
        if source_path is None:
            source_path = _record_decision(decision_type="SOURCE_QUALIFICATION", scope=source_scope,
                evidence=evidence_hashes, rationale=reason_fn("SOURCE_QUALIFICATION"),
                fixture=fixture, input_fn=input_fn, repo=repo)
        if fixture is not None:
            source = base.verify_fixture_owner_decision(source_path, fixture=fixture,
                                                        decision_type="SOURCE_QUALIFICATION")
        else:
            source = base.validate_production_owner_decision(source_path, "SOURCE_QUALIFICATION",
                                                              repo=repo)
        if source.get("decision") == "REJECT":
            return {"decision": "POLICY_ACCEPTED_SOURCE_REJECTED",
                    "policy_decision": _decision_hashes(policy_path),
                    "source_decision": _decision_hashes(source_path),
                    "registry_sequence": state["event_count"],
                    "registry_head_sha256": state["head_sha256"],
                    "production_authority_granted": False}
        source_authority_path = (_fixture_statement(authority, source_path, "SOURCE_QUALIFICATION")
                                 if fixture_authority else source_path)
        state = registry.append_successor_decision(successor_registry,
            "SOURCE_QUALIFICATION", source_authority_path, authority=authority, repo=repo)
        _require(state.get("accepted_policy") is True and state.get("accepted_source") is True and
                 state.get("production_authority_granted") is False and
                 state.get("historical_payload_verified") is False,
                 "SOURCE_ACCEPTANCE_LIFECYCLE_INVALID")
        return {"decision": "POLICY_AND_SOURCE_ACCEPTED",
                "policy_decision": _decision_hashes(policy_path),
                "source_decision": _decision_hashes(source_path),
                "registry_sequence": state["event_count"],
                "registry_head_sha256": state["head_sha256"],
                "historical_payload_verified": False,
                "production_authority_granted": False}


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", type=Path, default=DEFAULT_RELEASE_DIR)
    args = parser.parse_args(argv)
    try:
        release = verify_release(args.release_dir)
        policy_scope, source_scope, evidence = build_scopes(release)
        print(json.dumps({"release_sha256": release.zip_sha256,
            "release_manifest_sha256": release.release_manifest_sha256,
            "source_inventory_physical_sha256": release.source_inventory_physical_sha256,
            "validation_report_sha256": release.validation_report_sha256,
            "technical_review_sha256": release.technical_review_sha256,
            "policy_amendment_sha256": release.source_map[release.amendment_path],
            "source_count": len(release.source_map),
            "predecessor_sequence": base.BASE_SEQUENCE,
            "predecessor_head_sha256": base.BASE_HEAD,
            "historical_payload_status": "UNRECOVERED_UNVERIFIED",
            "policy_scope": "POLICY_ACCEPTANCE; execution authority false",
            "source_scope": "SOURCE_QUALIFICATION; execution authority false",
            "permit_issuance_authorized": False,
            "lease_activation_authorized": False,
            "live_production_authorized": False,
            "worker_authorized": False,
            "reconstruction_authorized": False,
            "publication_authorized": False,
            "continuation_authorized": False,
            "interactive": True}, sort_keys=True), flush=True)
        authority = registry.OwnerAuthority(repo=ROOT)
        result = run_acceptance_session(release=release, policy_scope=policy_scope,
            source_scope=source_scope, evidence_hashes=evidence,
            source_registry=ROOT / "workflow/governance/decision_registry_v100",
            successor_registry=registry.CANONICAL_ROOT, authority=authority,
            repo=ROOT)
        print(json.dumps(result, sort_keys=True), flush=True)
        return 0 if result["decision"] in ("POLICY_AND_SOURCE_ACCEPTED", "POLICY_REJECTED",
                                             "POLICY_ACCEPTED_SOURCE_REJECTED") else 2
    except (OwnerAcceptanceBlocked, base.RecoveryGovernanceBlocked,
            registry.SuccessorRegistryBlocked, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
