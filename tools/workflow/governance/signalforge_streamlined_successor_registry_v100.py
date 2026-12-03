"""Append-only streamlined-recovery registry successor.

Canonical use is gated by a real owner policy record and an independently
accepted source release in the existing v107 registry. The test authority
provider is cryptographically domain-separated and confined to marked
artifacts/srjpf/streamlined_test_authority_v100 roots; it cannot target the
canonical root.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import threading
from typing import Any
import uuid

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as base

ROOT = Path(__file__).resolve().parents[3]
VERSION = "v100"
EVENT_TYPE = "SIGNALFORGE_STREAMLINED_RECOVERY_REGISTRY_EVENT_V100"
CANONICAL_ROOT = ROOT / "workflow/governance/streamlined_recovery_registry_v100"
TEST_ROOT_PARENT = ROOT / "artifacts/srjpf/streamlined_test_authority_v100"
TEST_ROOT_RECORD = "streamlined_test_trust_root.json"
TEST_KEY_FILE = ".streamlined_test_trust_key"
DECISION_ORDER = ("POLICY_ACCEPTANCE", "SOURCE_QUALIFICATION",
                  "EVIDENCE_GAP_DISPOSITION", "FRESH_LINEAGE_AUTHORIZATION",
                  "HISTORICAL_CAMPAIGN_AUTHORIZATION")
REQUIRED_PRODUCTION_SOURCE_PATHS = frozenset({
    "tools/workflow/governance/signalforge_streamlined_recovery_candidate_v100.py",
    "tools/workflow/governance/signalforge_streamlined_successor_registry_v100.py",
    "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py",
    "tools/workflow/historical_replay/signalforge_streamlined_runtime_context_v100.py",
    "tools/workflow/historical_replay/sustain103_streamlined_v112_entrypoint_candidate_v100.py",
})
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_local_guard = threading.Lock()
_locks: dict[str, threading.RLock] = {}


class SuccessorRegistryBlocked(RuntimeError):
    """Fail-closed registry or authority error."""


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise SuccessorRegistryBlocked(reason)


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def file_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_object(path: Path) -> dict[str, Any]:
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "REGULAR_RECORD_REQUIRED")
    try:
        value = json.loads(path.read_bytes())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SuccessorRegistryBlocked("RECORD_JSON_INVALID") from exc
    require(isinstance(value, dict), "RECORD_OBJECT_REQUIRED")
    return value


def _test_root(root: Path) -> Path:
    original = Path(root)
    require(not original.is_symlink(), "TEST_AUTHORITY_ROOT_SYMLINK")
    root = original.resolve()
    isolated = TEST_ROOT_PARENT.resolve()
    require(root != isolated and root.is_relative_to(isolated) and not Path(root).is_symlink(),
            "TEST_AUTHORITY_ROOT_OUTSIDE_ISOLATION")
    marker_path = root / TEST_ROOT_RECORD
    marker = read_object(marker_path)
    require(marker == {"record_type": "SIGNALFORGE_NONPRODUCTION_TEST_TRUST_ROOT",
                       "fixture_only": True, "production_authority_granted": False,
                       "root_id": root.name}, "TEST_TRUST_ROOT_MARKER_INVALID")
    key_path = root / TEST_KEY_FILE
    require(key_path.is_file() and not key_path.is_symlink() and len(key_path.read_bytes()) == 32,
            "TEST_TRUST_ROOT_KEY_INVALID")
    return root


class IsolatedTestTrustRoot:
    """Test-only MAC authority. It has no canonical write/adoption/permit API."""
    def __init__(self, root: Path, *, create: bool = False):
        original = Path(root)
        require(not original.is_symlink(), "TEST_AUTHORITY_ROOT_SYMLINK")
        root = original.resolve()
        isolated = TEST_ROOT_PARENT.resolve()
        require(root != isolated and root.is_relative_to(isolated),
                "TEST_AUTHORITY_ROOT_OUTSIDE_ISOLATION")
        if create:
            root.mkdir(parents=True, exist_ok=True)
            marker = {"record_type": "SIGNALFORGE_NONPRODUCTION_TEST_TRUST_ROOT",
                      "fixture_only": True, "production_authority_granted": False,
                      "root_id": root.name}
            marker_path = root / TEST_ROOT_RECORD
            if marker_path.exists():
                require(read_object(marker_path) == marker, "TEST_TRUST_ROOT_MARKER_CONFLICT")
            else:
                marker_path.write_bytes(canonical(marker) + b"\n")
            key_path = root / TEST_KEY_FILE
            if not key_path.exists():
                with key_path.open("xb") as stream:
                    stream.write(secrets.token_bytes(32)); stream.flush(); os.fsync(stream.fileno())
        self.root = _test_root(root)
        self._key = (self.root / TEST_KEY_FILE).read_bytes()

    def authorize_test_scope(self, decision_type: str, scope: dict[str, Any]) -> Path:
        """Write a non-owner test statement. It is never accepted canonically."""
        require(decision_type in DECISION_ORDER and isinstance(scope, dict),
                "TEST_AUTHORITY_SCOPE_INVALID")
        record = {"record_type": "SIGNALFORGE_TEST_AUTHORITY_STATEMENT_V100",
                  "fixture_only": True, "production_authority_granted": False,
                  "trust_root_id": self.root.name, "decision_type": decision_type,
                  "scope": scope,
                  "issued_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                  .replace("+00:00", "Z"), "statement_id": uuid.uuid4().hex,
                  "statement_sha256": None, "test_mac": None}
        record["statement_sha256"] = digest({k: v for k, v in record.items()
                                            if k not in ("statement_sha256", "test_mac")})
        record["test_mac"] = hmac.new(self._key, canonical({k: v for k, v in record.items()
                                            if k != "test_mac"}), hashlib.sha256).hexdigest()
        directory = self.root / "authority_statements"
        directory.mkdir(exist_ok=True)
        path = directory / (record["statement_id"] + ".json")
        with path.open("xb") as stream:
            stream.write(canonical(record) + b"\n"); stream.flush(); os.fsync(stream.fileno())
        return path

    def verify_statement(self, path: Path, decision_type: str,
                         scope: dict[str, Any]) -> dict[str, Any]:
        path = Path(path).resolve()
        directory = (self.root / "authority_statements").resolve()
        require(path.is_relative_to(directory) and not Path(path).is_symlink(),
                "TEST_AUTHORITY_STATEMENT_PATH_INVALID")
        record = read_object(path)
        require(path.read_bytes() == canonical(record) + b"\n" and
                record.get("record_type") == "SIGNALFORGE_TEST_AUTHORITY_STATEMENT_V100" and
                record.get("fixture_only") is True and
                record.get("production_authority_granted") is False and
                record.get("trust_root_id") == self.root.name and
                record.get("decision_type") == decision_type and record.get("scope") == scope and
                record.get("statement_sha256") == digest({k: v for k, v in record.items()
                    if k not in ("statement_sha256", "test_mac")}) and
                hmac.compare_digest(record.get("test_mac", ""), hmac.new(self._key,
                    canonical({k: v for k, v in record.items() if k != "test_mac"}),
                    hashlib.sha256).hexdigest()), "TEST_AUTHORITY_STATEMENT_INVALID")
        return record


@dataclass(frozen=True)
class OwnerAuthority:
    """Canonical verifier rooted in the adopted charter's direct owner record.

    The independent owner record bootstraps this successor lifecycle. Requiring
    the blocked predecessor registry to accept SOURCE_QUALIFICATION first
    would make the lifecycle circular. Successor event ordering requires
    POLICY_ACCEPTANCE before SOURCE_QUALIFICATION becomes effective.
    """
    repo: Path = ROOT
    accepted_registry: Path = ROOT / "workflow/governance/decision_registry_v100"

    @property
    def production(self) -> bool:
        return True

    def verify_statement(self, path: Path, decision_type: str,
                         scope: dict[str, Any]) -> dict[str, Any]:
        path = Path(path).resolve()
        record = base.validate_production_owner_decision(path, decision_type,
                                                         repo=self.repo, require_approval=True)
        require(record["scope"] == scope, "OWNER_SCOPE_BINDING_INVALID")
        return record


def _authority_ref(provider: Any, path: Path, kind: str,
                   scope: dict[str, Any]) -> dict[str, str]:
    record = provider.verify_statement(path, kind, scope)
    return {"path": str(Path(path).resolve()), "physical_sha256": file_sha(path),
            "decision_sha256": record.get("record_sha256") or record.get("statement_sha256")}


def _check_scope(kind: str, scope: dict[str, Any]) -> None:
    require(isinstance(scope, dict), "DECISION_SCOPE_INVALID")
    authority_fields = ("permit_issuance_authorized", "lease_activation_authorized",
                        "worker_authorized", "reconstruction_authorized",
                        "publication_authorized", "live_production_authorized",
                        "production_authority_granted", "campaign_authority_granted",
                        "continuation_authorized")
    require(all(scope.get(field, False) is False for field in authority_fields),
            "ADMINISTRATIVE_DECISION_GRANTS_EXECUTION_AUTHORITY")
    if kind == "POLICY_ACCEPTANCE":
        sources = scope.get("runtime_sources")
        require(scope.get("scope_class") == "ADMINISTRATIVE_ONLY" and
                scope.get("base_sequence") == base.BASE_SEQUENCE and
                scope.get("base_head") == base.BASE_HEAD and
                scope.get("base_files_sha256") == base.BASE_FILES_SHA256 and
                scope.get("historical_payload_verified") is False and
                scope.get("historical_gap") == {
                    "path": base.GAP_PATH, "expected_sha256": base.GAP_EXPECTED_SHA256,
                    "current_sha256": base.GAP_CURRENT_SHA256,
                    "status": "UNRECOVERED_UNVERIFIED"} and
                isinstance(sources, dict) and bool(sources) and
                scope.get("runtime_source_set_sha256") == base.digest(sources) and
                HEX64.fullmatch(str(scope.get("policy_sha256", ""))), "POLICY_SCOPE_INVALID")
    elif kind == "SOURCE_QUALIFICATION":
        sources = scope.get("runtime_sources")
        require(scope.get("scope_class") == "ADMINISTRATIVE_ONLY" and
                isinstance(sources, dict) and sources and
                REQUIRED_PRODUCTION_SOURCE_PATHS.issubset(sources) and
                scope.get("runtime_source_set_sha256") == base.digest(sources) and
                HEX64.fullmatch(str(scope.get("release_sha256", ""))), "SOURCE_SCOPE_INVALID")
        for relative, expected in sources.items():
            target = (base.ROOT / relative).resolve()
            require(isinstance(relative, str) and not Path(relative).is_absolute() and
                    target.is_relative_to(base.ROOT.resolve()) and not target.is_symlink() and
                    target.is_file() and HEX64.fullmatch(str(expected)) and
                    file_sha(target) == expected, "QUALIFIED_SOURCE_HASH_MISMATCH:" + str(relative))
    elif kind == "EVIDENCE_GAP_DISPOSITION":
        require(scope.get("historical_payload_verified") is False and
                scope.get("historical_gap") == {
                    "path": base.GAP_PATH, "expected_sha256": base.GAP_EXPECTED_SHA256,
                    "current_sha256": base.GAP_CURRENT_SHA256,
                    "status": "UNRECOVERED_UNVERIFIED"}, "HISTORICAL_GAP_DISPOSITION_SCOPE_INVALID")
    elif kind == "FRESH_LINEAGE_AUTHORIZATION":
        require(scope.get("date") == "2023-06-27" and
                scope.get("scope_class") == "ADMINISTRATIVE_ONLY" and
                scope.get("parent_attempt_ids") == [base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT] and
                scope.get("attempt_id") not in (base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT) and
                re.fullmatch(r"[0-9a-f]{32}", str(scope.get("attempt_id", ""))) and
                scope.get("lineage_sequence") == 3 and scope.get("max_attempts") == 1 and
                scope.get("retry_dates") == [] and
                scope.get("production_authority_granted") is False and
                HEX64.fullmatch(str(scope.get("namespace_sha256", ""))) and
                HEX64.fullmatch(str(scope.get("release_sha256", ""))) and
                HEX64.fullmatch(str(scope.get("source_map_sha256", ""))) and
                HEX64.fullmatch(str(scope.get("prefix_proof_sha256", ""))),
                "FRESH_LINEAGE_SCOPE_INVALID")
    elif kind == "HISTORICAL_CAMPAIGN_AUTHORIZATION":
        campaign = base.validate_campaign(scope, fixture_mode=False)
        lineage = scope.get("exceptional_attempt_id")
        if "2023-06-27" in campaign["dates"]:
            require(lineage not in (base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT) and
                    scope.get("exceptional_parent_attempt_ids") ==
                    [base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT] and
                    scope.get("exceptional_lineage_sequence") == 3, "CAMPAIGN_LINEAGE_BINDING_INVALID")
    else:
        raise SuccessorRegistryBlocked("DECISION_TYPE_UNSUPPORTED")


def _prefix(registry: Path) -> dict[str, Any]:
    root = Path(registry).resolve()
    canonical_root = (ROOT / "workflow/governance/decision_registry_v100").resolve()
    state = base.verify_base(canonical_root)
    source_rows = v102._event_files(canonical_root)
    rows = v102._event_files(root)
    require(len(source_rows) >= base.BASE_SEQUENCE and len(rows) >= base.BASE_SEQUENCE and
            all(seq == i + 1 for i, (seq, _, _) in enumerate(source_rows[:base.BASE_SEQUENCE])) and
            all(seq == i + 1 for i, (seq, _, _) in enumerate(rows[:base.BASE_SEQUENCE])),
            "ACCEPTED_PREFIX_SEQUENCE_INVALID")
    for (_, _, source), (_, _, copy) in zip(source_rows[:base.BASE_SEQUENCE],
                                             rows[:base.BASE_SEQUENCE]):
        require(source.name == copy.name and source.read_bytes() == copy.read_bytes(),
                "ACCEPTED_PREFIX_NOT_BYTE_EXACT")
    inventory = {path.name: file_sha(path) for _, _, path in rows[:base.BASE_SEQUENCE]}
    require(base.digest(inventory) == base.BASE_FILES_SHA256,
            "ACCEPTED_PREFIX_FILE_INVENTORY_MISMATCH")
    return {**state, "rows": rows, "prefix_rows": rows[:base.BASE_SEQUENCE]}


@contextmanager
def _writer_lock(root: Path):
    with _local_guard:
        lock = _locks.setdefault(str(root.resolve()).casefold(), threading.RLock())
    with lock:
        stream = v102._lock(root / ".writer-streamlined-v100.lock")
        try:
            yield
        finally:
            v102._unlock(stream)


def _event(sequence: int, kind: str, previous: str, body: dict[str, Any], *,
           fixture_only: bool, occurred_at_utc: str) -> dict[str, Any]:
    record = {"record_type": EVENT_TYPE, "registry_version": VERSION,
              "sequence": sequence,
              "event_id": digest([VERSION, sequence, kind, previous, body])[:32],
              "event_type": kind, "occurred_at_utc": occurred_at_utc,
              "previous_record_sha256": previous, "fixture_only": fixture_only,
              "production_authority_granted": False, "historical_payload_verified": False,
              "body": body, "record_sha256": None}
    record["record_sha256"] = digest(record)
    return record


def _decision_timestamp(record: dict[str, Any]) -> str:
    value = record.get("decided_at_utc") or record.get("issued_at_utc")
    require(isinstance(value, str) and value.endswith("Z"),
            "AUTHORITY_DECISION_TIMESTAMP_REQUIRED")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SuccessorRegistryBlocked("AUTHORITY_DECISION_TIMESTAMP_INVALID") from exc
    require(parsed.tzinfo is not None and parsed.utcoffset().total_seconds() == 0,
            "AUTHORITY_DECISION_TIMESTAMP_INVALID")
    return value


def _record_at(root: Path, sequence: int, kind: str, previous: str,
               body: dict[str, Any], authority_record: dict[str, Any], *,
               fixture_only: bool) -> dict[str, Any]:
    return _event(sequence, kind, previous, body, fixture_only=fixture_only,
                  occurred_at_utc=_decision_timestamp(authority_record))


def verify_successor_registry(registry: Path, *, authority: Any,
                              repo: Path = ROOT, allow_pending: bool = False) -> dict[str, Any]:
    root = Path(registry).resolve()
    is_test = isinstance(authority, IsolatedTestTrustRoot)
    if is_test:
        _test_root(authority.root)
        require(root.is_relative_to(authority.root), "TEST_REGISTRY_OUTSIDE_TRUST_ROOT")
    else:
        require(isinstance(authority, OwnerAuthority) and root == CANONICAL_ROOT.resolve(),
                "CANONICAL_AUTHORITY_OR_ROOT_INVALID")
    prefix = _prefix(root)
    rows = prefix["rows"]
    suffix = rows[base.BASE_SEQUENCE:]
    require(len(suffix) >= 1, "SUCCESSOR_MIGRATION_REQUIRED")
    previous = base.BASE_HEAD
    verified: list[dict[str, Any]] = []
    pending = [p for p in root.iterdir() if p.name.startswith((".pending-", ".p-"))]
    require(allow_pending or not pending, "SUCCESSOR_PENDING_WRITE_PRESENT")
    require(len(pending) <= 1, "SUCCESSOR_PENDING_WRITE_CONFLICT")
    expected_order = ("REGISTRY_EPOCH_MIGRATION", *DECISION_ORDER)
    require(len(suffix) <= len(expected_order), "SUCCESSOR_EVENT_COUNT_INVALID")
    for offset, (seq, event_id, path) in enumerate(suffix):
        record = read_object(path)
        expected_kind = expected_order[offset]
        require(seq == base.BASE_SEQUENCE + offset + 1 and
                record.get("sequence") == seq and record.get("event_id") == event_id and
                record.get("event_type") == expected_kind and
                record.get("record_type") == EVENT_TYPE and
                record.get("registry_version") == VERSION and
                record.get("previous_record_sha256") == previous and
                record.get("record_sha256") == digest({**record, "record_sha256": None}) and
                path.read_bytes() == canonical(record) + b"\n" and
                record.get("historical_payload_verified") is False and
                record.get("production_authority_granted") is False and
                record.get("fixture_only") is is_test, "SUCCESSOR_EVENT_CHAIN_INVALID")
        body = record.get("body", {})
        if offset == 0:
            require(body.get("base_sequence") == base.BASE_SEQUENCE and
                    body.get("base_head_sha256") == base.BASE_HEAD and
                    body.get("base_files_sha256") == base.BASE_FILES_SHA256 and
                    body.get("historical_gap", {}).get("status") == "UNRECOVERED_UNVERIFIED" and
                    body.get("historical_payload_verified") is False,
                    "MIGRATION_BRIDGE_INVALID")
            ref = body.get("authority_refs", {}).get("POLICY_ACCEPTANCE")
            scope = body.get("authority_scopes", {}).get("POLICY_ACCEPTANCE")
            require(isinstance(ref, dict) and isinstance(scope, dict) and
                    set(body.get("authority_refs", {})) == {"POLICY_ACCEPTANCE"} and
                    set(body.get("authority_scopes", {})) == {"POLICY_ACCEPTANCE"},
                    "BOOTSTRAP_POLICY_AUTHORITY_REFERENCE_MISSING")
            checked = authority.verify_statement(Path(ref.get("path", "")),
                                                 "POLICY_ACCEPTANCE", scope)
            observed = {"path": str(Path(ref["path"]).resolve()),
                        "physical_sha256": file_sha(Path(ref["path"])),
                        "decision_sha256": checked.get("record_sha256") or
                                           checked.get("statement_sha256")}
            require(observed == ref, "BOOTSTRAP_AUTHORITY_REFERENCE_MISMATCH")
            _check_scope("POLICY_ACCEPTANCE", scope)
        else:
            kind = expected_kind
            _check_scope(kind, body.get("scope", {}))
            ref = body.get("authority_ref")
            require(isinstance(ref, dict), "DECISION_AUTHORITY_REFERENCE_MISSING")
            checked = authority.verify_statement(Path(ref.get("path", "")), kind,
                                                  body["scope"])
            observed = {"path": str(Path(ref["path"]).resolve()),
                        "physical_sha256": file_sha(Path(ref["path"])),
                        "decision_sha256": checked.get("record_sha256") or
                                           checked.get("statement_sha256")}
            require(observed == ref, "DECISION_AUTHORITY_REFERENCE_MISMATCH")
            require(body.get("predecessor_event_sha256") == previous,
                    "SUCCESSOR_DECISION_PREDECESSOR_MISMATCH")
        verified.append(record); previous = record["record_sha256"]
    # Each scope is an explicit ordered gate. No later event may exist before
    # its predecessor decision is present and verified.
    if len(verified) >= 3:
        policy_scope = verified[1]["body"]["scope"]
        source_scope = verified[2]["body"]["scope"]
        require(source_scope.get("runtime_sources") == policy_scope.get("runtime_sources") and
                source_scope.get("runtime_source_set_sha256") == policy_scope.get("runtime_source_set_sha256"),
                "POLICY_SOURCE_RUNTIME_SET_MISMATCH")
    if len(verified) >= 5:
        source_scope = verified[2]["body"]["scope"]
        lineage_scope = verified[4]["body"]["scope"]
        require(lineage_scope.get("release_sha256") == source_scope.get("release_sha256") and
                lineage_scope.get("source_map_sha256") == source_scope.get("source_map_sha256"),
                "LINEAGE_SOURCE_AUTHORITY_MISMATCH")
    if len(verified) >= 6:
        source_scope = verified[2]["body"]["scope"]
        lineage_scope = verified[4]["body"]["scope"]
        campaign_scope = verified[5]["body"]["scope"]
        require(campaign_scope.get("release_sha256") == source_scope.get("release_sha256") and
                campaign_scope.get("source_map_sha256") == source_scope.get("source_map_sha256") and
                campaign_scope.get("exceptional_attempt_id") == lineage_scope.get("attempt_id") and
                campaign_scope.get("exceptional_parent_attempt_ids") == lineage_scope.get("parent_attempt_ids") and
                campaign_scope.get("exceptional_lineage_sequence") == lineage_scope.get("lineage_sequence") and
                campaign_scope.get("exceptional_lineage_authorization_sha256") ==
                    verified[4]["record_sha256"], "CAMPAIGN_AUTHORITY_BINDING_INVALID")
    return {"event_count": base.BASE_SEQUENCE + len(suffix),
            "head_sha256": previous, "base_head_sha256": base.BASE_HEAD,
            "base_files_sha256": base.BASE_FILES_SHA256,
            "event_integrity_verified": True, "pending_write_count": 0,
            "historical_payload_verified": False,
            "historical_gap": {"path": base.GAP_PATH,
                "expected_sha256": base.GAP_EXPECTED_SHA256,
                "current_sha256": base.GAP_CURRENT_SHA256,
                "status": "UNRECOVERED_UNVERIFIED"},
            "fixture_only": is_test, "production_authority_granted": False,
            "successor_events": verified,
            "pending_paths": pending,
            "accepted_policy": len(suffix) >= 2,
            "accepted_source": len(suffix) >= 3,
            "gap_disposition_recorded": len(suffix) >= 4,
            "fresh_lineage_authorized": len(suffix) >= 5,
            "campaign_authorized": len(suffix) == 6}


def _copy_prefix(source: Path, destination: Path) -> None:
    source = Path(source).resolve(); destination = Path(destination).resolve()
    base.verify_base(source)
    require(destination != source and not destination.is_relative_to(source),
            "SUCCESSOR_DESTINATION_MUST_BE_SEPARATE")
    source_rows = v102._event_files(source)[:base.BASE_SEQUENCE]
    destination.mkdir(parents=True, exist_ok=True)
    require(not destination.is_symlink(), "SUCCESSOR_ROOT_SYMLINK")
    for _, _, source_path in source_rows:
        target = destination / source_path.name
        raw = source_path.read_bytes()
        if target.exists():
            require(target.is_file() and not target.is_symlink() and target.read_bytes() == raw,
                    "SUCCESSOR_PREFIX_CONFLICT")
        else:
            with target.open("xb") as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    copied = {p.name: file_sha(p) for _, _, p in v102._event_files(destination)[:base.BASE_SEQUENCE]}
    require(len(copied) == base.BASE_SEQUENCE and digest(copied) == base.BASE_FILES_SHA256,
            "SUCCESSOR_PREFIX_NOT_BYTE_EXACT")


def bootstrap_successor_registry(source_registry: Path, destination: Path, *,
                                 policy_path: Path,
                                 authority: Any, repo: Path = ROOT,
                                 inject=lambda _stage: None) -> dict[str, Any]:
    """Bootstrap from the independently owner-approved policy decision.

    Source qualification is a separate later event and cannot become effective
    before the policy event. This avoids requiring the blocked predecessor
    registry to accept the successor source first.
    Canonical invocation writes only CANONICAL_ROOT. Test invocation writes
    only inside the test trust root. The legacy registry is never modified.
    """
    source_registry = Path(source_registry).resolve(); dest = Path(destination).resolve()
    is_test = isinstance(authority, IsolatedTestTrustRoot)
    if is_test:
        _test_root(authority.root)
        require(dest.is_relative_to(authority.root), "TEST_SUCCESSOR_DESTINATION_OUTSIDE_ROOT")
    else:
        require(isinstance(authority, OwnerAuthority) and dest == CANONICAL_ROOT.resolve(),
                "CANONICAL_SUCCESSOR_DESTINATION_INVALID")
    base.verify_base(source_registry, repo=repo)
    policy = authority.verify_statement(policy_path, "POLICY_ACCEPTANCE",
                                        _scope_from_authority(authority, policy_path, "POLICY_ACCEPTANCE"))
    _check_scope("POLICY_ACCEPTANCE", policy["scope"])
    dest.mkdir(parents=True, exist_ok=True)
    require(not dest.is_symlink(), "SUCCESSOR_ROOT_SYMLINK")
    with _writer_lock(dest):
        _copy_prefix(source_registry, dest)
        current = v102._event_files(dest)
        suffix = current[base.BASE_SEQUENCE:]
        body = {"base_sequence": base.BASE_SEQUENCE, "base_head_sha256": base.BASE_HEAD,
                "base_files_sha256": base.BASE_FILES_SHA256,
                "historical_gap": {"path": base.GAP_PATH,
                    "expected_sha256": base.GAP_EXPECTED_SHA256,
                    "current_sha256": base.GAP_CURRENT_SHA256,
                    "status": "UNRECOVERED_UNVERIFIED"},
                "historical_payload_verified": False,
                "authority_scopes": {"POLICY_ACCEPTANCE": policy["scope"]},
                "authority_refs": {
                    "POLICY_ACCEPTANCE": {"path": str(Path(policy_path).resolve()),
                        "physical_sha256": file_sha(policy_path),
                        "decision_sha256": policy.get("record_sha256") or policy.get("statement_sha256")}}}
        expected = _event(base.BASE_SEQUENCE + 1, "REGISTRY_EPOCH_MIGRATION",
                          base.BASE_HEAD, body, fixture_only=is_test,
                          occurred_at_utc=_decision_timestamp(policy))
        if suffix:
            require(suffix[0][0] == expected["sequence"] and
                    suffix[0][1] == expected["event_id"] and
                    suffix[0][2].read_bytes() == canonical(expected) + b"\n",
                    "SUCCESSOR_BOOTSTRAP_CONFLICT")
        else:
            v102._publish(dest, expected, inject=inject)
        inject("after_migration")
    # Publish policy as the first decision event after the migration. If an
    # interruption occurs between these writes, an identical retry verifies
    # and completes the missing policy event without rewriting event 79.
    append_successor_decision(dest, "POLICY_ACCEPTANCE", policy_path,
                              authority=authority, repo=repo, inject=inject)
    return verify_successor_registry(dest, authority=authority, repo=repo)


def _scope_from_authority(authority: Any, path: Path, kind: str) -> dict[str, Any]:
    if isinstance(authority, IsolatedTestTrustRoot):
        rec = read_object(path)
        return rec.get("scope", {})
    rec = base.validate_production_owner_decision(Path(path), kind,
        repo=authority.repo, require_approval=True)
    return rec.get("scope", {})


def append_successor_decision(registry: Path, decision_type: str, decision_path: Path, *,
                              authority: Any, repo: Path = ROOT,
                              inject=lambda _stage: None) -> dict[str, Any]:
    require(decision_type in DECISION_ORDER, "DECISION_TYPE_INVALID")
    scope = _scope_from_authority(authority, decision_path, decision_type)
    _check_scope(decision_type, scope)
    ref = _authority_ref(authority, decision_path, decision_type, scope)
    root = Path(registry).resolve()
    if isinstance(authority, IsolatedTestTrustRoot):
        require(root.is_relative_to(authority.root), "TEST_REGISTRY_OUTSIDE_TRUST_ROOT")
    else:
        require(isinstance(authority, OwnerAuthority) and root == CANONICAL_ROOT.resolve(),
                "CANONICAL_AUTHORITY_OR_ROOT_INVALID")
    with _writer_lock(root):
        state = verify_successor_registry(root, authority=authority, repo=repo,
                                          allow_pending=True)
        index = state["event_count"] - base.BASE_SEQUENCE - 1
        expected_index = DECISION_ORDER.index(decision_type)
        if index > expected_index:
            existing = state["successor_events"][expected_index + 1]
            expected_body = {"scope": scope, "authority_ref": ref,
                             "predecessor_event_sha256": existing.get("previous_record_sha256")}
            expected_record = _event(existing["sequence"], decision_type,
                existing["previous_record_sha256"], expected_body,
                fixture_only=isinstance(authority, IsolatedTestTrustRoot),
                occurred_at_utc=_decision_timestamp(_read_authority(authority, decision_path,
                                                                      decision_type, scope)))
            require(existing == expected_record, "SUCCESSOR_DUPLICATE_DECISION_CONFLICT")
            require(not state.get("pending_paths"), "SUCCESSOR_PENDING_WRITE_CONFLICT")
            return state
        require(index == expected_index, "SUCCESSOR_GATE_ORDER_INVALID")
        body = {"scope": scope, "authority_ref": ref,
                "predecessor_event_sha256": state["head_sha256"]}
        authority_record = _read_authority(authority, decision_path, decision_type, scope)
        event = _event(state["event_count"] + 1, decision_type,
                       state["head_sha256"], body,
                       fixture_only=isinstance(authority, IsolatedTestTrustRoot),
                       occurred_at_utc=_decision_timestamp(authority_record))
        if state.get("pending_paths"):
            pending = state["pending_paths"][0]
            require(pending.name == f".pending-{event['event_id']}.json" and
                    pending.read_bytes() == canonical(event) + b"\n",
                    "SUCCESSOR_PENDING_EVENT_NOT_REPLAYABLE")
        v102._publish(root, event, inject=inject)
        return verify_successor_registry(root, authority=authority, repo=repo)


def _read_authority(authority: Any, path: Path, kind: str,
                    scope: dict[str, Any]) -> dict[str, Any]:
    return authority.verify_statement(path, kind, scope)


def verify_canonical_rejects_test_authority(registry: Path, *, repo: Path = ROOT) -> None:
    """Explicit guard used by negative tests and operator diagnostics."""
    require(Path(registry).resolve() != CANONICAL_ROOT.resolve(),
            "TEST_AUTHORITY_CANNOT_TARGET_CANONICAL_ROOT")
    raise SuccessorRegistryBlocked("TEST_AUTHORITY_REJECTED_FOR_CANONICAL_OPERATION")
