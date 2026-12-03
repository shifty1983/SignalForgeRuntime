"""Unaccepted, narrowly scoped recovery-policy/bootstrap candidate.

The legacy payload never acquires a successful hash result. The accepted
78-event prefix remains byte-exact, with one explicit unresolved reference.
This module provides a versioned append-only successor lifecycle confined to
marked test roots. It has no production writer: the
accepted administrative supplement does not authorize this recovery-policy
gate, so canonical append remains unavailable pending an accepted amendment.
The module never authors owner decisions or grants recovery execution
authority.
"""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import textwrap
import types

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_admin_registry_successor_v103 as v103
from tools.workflow.governance import signalforge_admin_registry_successor_v104 as v104
from tools.workflow.governance import signalforge_admin_registry_successor_v105 as v105
from tools.workflow.governance import signalforge_admin_registry_successor_v106 as v106
from tools.workflow.governance import signalforge_admin_registry_successor_v107 as v107

ROOT = Path(__file__).resolve().parents[3]
BASE_SEQUENCE = 78
BASE_HEAD = "4e87be85f3fe09a496d03cde5906b9e798488ec314e533ed17ba8aac3567e941"
BASE_FILES_SHA = "288902615acbbb48d343e62c1b48063976f4cd5c4b96af7d0d2fc72ff1252147"
GAP_PATH = "artifacts/storage_governance/3638523009/admission_state_v100.json"
GAP_SHA = "b2413ff10c2d6d856da839bf91092db6980eb5ba99b1c1f3e53c13ac527740fc"
GAP_DECISION_SHA = "d7e787f8a52b862e7bac784db939a86365ff1a6c58bd6e65433743f29782c3c5"
OLD_LEASE = "2b50fecb297b4d40bceb468eda1d5284"
USED_LEASE = "a0f161d361d84ea49f784df839f7aa86"
OLD_ATTEMPT = "b6d0a70da88a4888903ee5d6734b9158"
USED_ATTEMPT = "7762ceaa377644fd9b4ecda9a03e4f00"
DATE = "2023-06-27"
GAP = {"path": GAP_PATH, "expected_sha256": GAP_SHA,
       "affected_sequences": list(range(37, 43)), "payload_verified": False,
       "status": "UNRECOVERED_LIMITED_BACKUP_COVERAGE"}
MARKER = {"format": "SUSTAIN103_RECONCILIATION_FIXTURE_V100",
          "fixture_only": True, "production_authority": False}
EVENTS = ("GATE_OPENED", "GATE_CLOSED", "GATE_DOCUMENTED", "OWNER_DECISION", "MARK_ACCEPTED", "ADVANCE")
KINDS = ("POLICY_ACCEPTANCE", "SOURCE_QUALIFICATION", "EXCEPTIONAL_ATTEMPT_AUTHORIZATION")
GATES = tuple("ADMIN_SUSTAIN103_RECONCILIATION_" + x + "_V100" for x in KINDS)
SHA = re.compile(r"[0-9a-f]{64}\Z")
UUID = re.compile(r"[0-9a-f]{32}\Z")
RECOVERY_EVENT_TYPE = "SIGNALFORGE_SUSTAIN103_RECOVERY_ADMIN_EVENT_V101"
POLICY_OPERATION = "ACCEPT_SUSTAIN103_EVIDENCE_RECONCILIATION_POLICY_V100"
SOURCE_OPERATION = "QUALIFY_SUSTAIN103_EVIDENCE_RECONCILIATION_RELEASE_V100"
POLICY_PATH = "docs/governance/sustain103_evidence_reconciliation_candidate_v100.md"
ACCEPTED_CHARTER_SHA = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
ADOPTION_PATH = "artifacts/current_run/signalforge_single_owner_governance_charter_v100/charter_adoption_decision_v101.json"


class ReconciliationBlocked(RuntimeError):
    pass


def require(condition, code):
    if not condition:
        raise ReconciliationBlocked(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    p = Path(path)
    require(p.is_file() and not p.is_symlink(), "REGULAR_FILE_REQUIRED")
    try:
        d = json.loads(p.read_bytes())
    except (ValueError, UnicodeError) as exc:
        raise ReconciliationBlocked("JSON_INVALID") from exc
    require(isinstance(d, dict), "OBJECT_REQUIRED")
    return d


def fixture_root(root):
    root = Path(root).resolve()
    require(root.parent == ROOT / "artifacts/srjpf" and root.name.startswith('recon_') and
            not root.is_symlink(), "ISOLATED_ROOT_REQUIRED")
    require(read(root / "fixture_only.json") == MARKER, "FIXTURE_MARKER_REQUIRED")
    return root


def confined(path, root):
    path = Path(path).resolve()
    root = Path(root).resolve()
    require(path.is_relative_to(root) and path != root and not path.is_symlink(), "PATH_OUTSIDE_ISOLATION")
    return path


def publish(path, raw):
    """Existing flush/no-replace primitive, with a short pending filename."""
    path = Path(path)
    if path.exists():
        require(path.read_bytes() == raw, "IMMUTABLE_CONTENT_CONFLICT")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.parent / (".p-" + hashlib.sha256(raw).hexdigest()[:20])
    if pending.exists():
        require(pending.read_bytes() == raw, "PENDING_CONTENT_CONFLICT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    try:
        v102.v100._move_file_write_through(pending, path)
    except OSError:
        require(path.is_file() and path.read_bytes() == raw, 'IMMUTABLE_PUBLISH_FAILED')


def _adapt_checks(function, namespace, loop_name):
    """Replace only physical-reference loops, never their hash return values."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    count = 0
    class Replace(ast.NodeTransformer):
        def visit_For(self, node):
            nonlocal count
            if isinstance(node.target, ast.Tuple) and [x.id for x in node.target.elts] == loop_name:
                count += 1
                statement = "verify_references(record, decision_path if 'decision_path' in locals() else path, repo)"
                return ast.copy_location(ast.parse(statement).body[0], node)
            return self.generic_visit(node)
    tree = Replace().visit(tree)
    require(count == 1, "ACCEPTED_EVIDENCE_LOOP_CHANGED")
    exec(compile(ast.fix_missing_locations(tree), str(Path(__file__)), "exec"), namespace)
    return namespace[function.__name__]


def legacy_registry(registry, *, repo=ROOT):
    """Read-only diagnostics: strict legacy integrity plus one truthful gap."""
    repo, registry = Path(repo).resolve(), Path(registry).resolve()
    inventory_path = repo / 'artifacts/srjpf/v112_final_20261030/source_inventory_v112.json'
    require(sha(inventory_path) == '464b1e4622b02ba79bbb35e953119869d692802895270ff43b689b52be7867f2',
            'ACCEPTED_SOURCE_INVENTORY_CHANGED')
    for source in read(inventory_path)['sources']:
        require(sha(repo / source['path']) == source['sha256'],
                'ACCEPTED_RUNTIME_SOURCE_CHANGED:' + source['path'])
    rows = v102._event_files(registry)
    require(len(rows) >= BASE_SEQUENCE, "BASE_78_REQUIRED")
    actual = {p.name: sha(p) for _, _, p in rows[:BASE_SEQUENCE]}
    require(digest(actual) == BASE_FILES_SHA, "ACCEPTED_EVENT_BYTES_CHANGED")
    evidence_results = {}

    def verify_references(record, owner_path, repo):
        refs = v102._decision_evidence_hashes(record)
        for rel, expected in refs.items():
            p = (repo / rel).resolve()
            require(p.is_relative_to(repo) and not p.is_symlink() and p.is_file(), "EVIDENCE_MISSING:" + rel)
            observed = sha(p)
            if observed != expected:
                require(rel == GAP_PATH and expected == GAP_SHA and sha(owner_path) == GAP_DECISION_SHA,
                        "UNDECLARED_EVIDENCE_GAP:" + rel)
                evidence_results[rel] = {**GAP, "observed_operational_sha256": observed}

    modules = (v102, v103, v104, v105, v106, v107)
    clones = {m: types.SimpleNamespace(**vars(m)) for m in modules}
    namespaces = {}
    for m in modules:
        ns = dict(vars(m))
        for k, val in list(ns.items()):
            if isinstance(val, types.ModuleType) and val in clones:
                ns[k] = clones[val]
        namespaces[m] = ns
        for name, fn in vars(m).items():
            if inspect.isfunction(fn) and fn.__module__ == m.__name__:
                clone = types.FunctionType(fn.__code__, ns, fn.__name__, fn.__defaults__, fn.__closure__)
                clone.__kwdefaults__ = fn.__kwdefaults__
                setattr(clones[m], name, clone)
                ns[name] = clone
    ns = namespaces[v102]
    ns["verify_references"] = verify_references
    loaded = _adapt_checks(v102._load_decision, ns, ["rel", "expected_hash"])
    checked = _adapt_checks(v102._verify_event_evidence, ns, ["relative", "expected"])
    clones[v102]._load_decision = loaded
    clones[v102]._verify_event_evidence = checked
    ns.update(_load_decision=loaded, _verify_event_evidence=checked)
    # Read exactly the accepted 78-event prefix, including all versioned schemas.
    base_files = rows[:BASE_SEQUENCE]
    def files_only(_root):
        if Path(_root).resolve() == registry:
            return base_files
        require(Path(_root).resolve() == repo / 'workflow/governance/decision_registry_v100',
                "REGISTRY_LOCATOR_CHANGED")
        return v102._event_files(_root)
    namespaces[v102]["_event_files"] = files_only
    clones[v102]._event_files = files_only
    def legacy_pending(root):
        legacy = []
        for pending in root.glob('.pending-*.json'):
            event = read(pending)
            if (event.get('record_type') == 'SUSTAIN103_RECONCILIATION_FIXTURE_EVENT_V100' and
                    type(event.get('sequence')) is int and event['sequence'] > BASE_SEQUENCE and
                    event.get('fixture_only') is True and
                    event.get('record_sha256') == digest({**event, 'record_sha256': None})):
                continue  # The successor append validates this tail independently.
            legacy.append(pending)
        return legacy
    tree = ast.parse(textwrap.dedent(inspect.getsource(v107._scan_release_groups)))
    assignments = 0
    class Pending(ast.NodeTransformer):
        def visit_Assign(self, node):
            nonlocal assignments
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == 'pending':
                assignments += 1
                return ast.copy_location(ast.parse('pending = legacy_pending(root)').body[0], node)
            return self.generic_visit(node)
    tree = Pending().visit(tree)
    require(assignments == 1, 'ACCEPTED_PENDING_READER_CHANGED')
    namespaces[v107]['legacy_pending'] = legacy_pending
    exec(compile(ast.fix_missing_locations(tree), str(Path(__file__)), 'exec'), namespaces[v107])
    clones[v107]._scan_release_groups = namespaces[v107]['_scan_release_groups']
    result = clones[v107].verify_registry(registry, repo=repo, source_root=repo)
    require(result["event_count"] == BASE_SEQUENCE and result["head_sha256"] == BASE_HEAD,
            "BASE_REGISTRY_HEAD_INVALID")
    return {**result, "event_integrity_verified": True, "historical_payload_verified": not evidence_results,
            "unresolved_evidence": list(evidence_results.values()), "base_files_sha256": digest(actual),
            "production_authority_granted": False}


def owner_record(path, kind, root):
    root = fixture_root(root)
    path = confined(path, root)
    d = read(path)
    require(path.read_bytes() == canonical(d) + b"\n" and
            d.get("record_sha256") == digest({**d, "record_sha256": None}), "OWNER_RECORD_DIGEST_INVALID")
    s = d.get("scope", {})
    require(d.get("record_type") == "FIXTURE_OWNER_DECISION_NOT_PRODUCTION" and
            d.get("decision_type") == kind and d.get("decision") == "APPROVE" and
            d.get("owner") == {"identity": "FIXTURE_OWNER_NOT_HUMAN", "fixture_only": True} and
            s.get("fixture_only") is True and s.get("production_authority_granted") is False and
            s.get("base_sequence") == BASE_SEQUENCE and s.get("base_head") == BASE_HEAD and
            s.get("base_files_sha256") == BASE_FILES_SHA and s.get("gap") == GAP,
            "OWNER_SCOPE_INVALID")
    require(isinstance(d.get("decision_id"), str) and d["decision_id"].startswith("FIXTURE-"), "OWNER_ID_INVALID")
    try:
        stamp = datetime.fromisoformat(d["decided_at_utc"].replace("Z", "+00:00"))
        require(stamp.utcoffset().total_seconds() == 0 and stamp <= datetime.now(timezone.utc), "OWNER_TIMESTAMP_INVALID")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ReconciliationBlocked("OWNER_TIMESTAMP_INVALID") from exc
    for rel, expected in s.get("immutable_evidence", {}).items():
        evidence = confined(root / rel, root)
        require(SHA.fullmatch(str(expected)) and sha(evidence) == expected, "IMMUTABLE_EVIDENCE_CHANGED")
    for rel, expected in s.get("runtime_sources", {}).items():
        source = (ROOT / rel).resolve()
        require(source.is_relative_to(ROOT) and not source.is_symlink() and sha(source) == expected,
                "QUALIFIED_SOURCE_CHANGED:" + rel)
    return d


def validate_owner_decision_record(path, kind, *, repo=ROOT, fixture_root_path=None):
    """Validate the adopted-charter v100 owner schema without authoring it.

    This is a read-only consumer.  A fixture record is accepted only when the
    caller supplies its marked fixture root; that result is never production
    authority.  The function intentionally does not append or mark a decision
    accepted.
    """
    repo = Path(repo).resolve()
    path = Path(path).resolve()
    require(path.is_relative_to(repo) and path != repo and not path.is_symlink() and path.is_file(),
            "OWNER_DECISION_PATH_INVALID")
    raw = path.read_bytes()
    d = read(path)
    if d.get("record_type") == "FIXTURE_OWNER_DECISION_NOT_PRODUCTION":
        require(fixture_root_path is not None, "FIXTURE_DECISION_NOT_PRODUCTION_AUTHORITY")
        fx = fixture_root(fixture_root_path)
        require(path.is_relative_to(fx), "FIXTURE_DECISION_PATH_INVALID")
        return owner_record(path, kind, fx)
    require(raw == canonical(d) + b"\n" and
            d.get("record_type") == "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" and
            d.get("record_version") == "v100" and d.get("decision_type") == kind and
            d.get("decision") == "APPROVE" and
            d.get("record_sha256") == digest({**d, "record_sha256": None}),
            "OWNER_DECISION_SCHEMA_OR_DIGEST_INVALID")
    scope = d.get("scope")
    require(isinstance(scope, dict), "OWNER_SCOPE_INVALID")
    if scope.get("fixture_only") is True:
        require(fixture_root_path is not None, "FIXTURE_DECISION_NOT_PRODUCTION_AUTHORITY")
        fx = fixture_root(fixture_root_path)
        require(path.is_relative_to(fx), "FIXTURE_DECISION_PATH_INVALID")
        return d
    adopted = v102.v100.load_adopted_authority(repo)
    require(sha(repo / POLICY_PATH) != "" and
            adopted.get("owner_identity") == "Tony Greener" and
            adopted.get("stable_owner_identifier") == "Tony Greener" and
            adopted.get("charter_sha256") == ACCEPTED_CHARTER_SHA and
            adopted.get("adoption_path") == ADOPTION_PATH and
            adopted.get("adoption_record_sha256") and
            adopted.get("adoption_file_sha256") == sha(repo / ADOPTION_PATH),
            "ADOPTED_OWNER_AUTHORITY_INVALID")
    owner = d.get("owner", {})
    require(owner.get("full_identity") == "Tony Greener" and
            owner.get("stable_owner_identifier") == "Tony Greener" and
            "system owner" in str(owner.get("role", "")).lower() and
            ACCEPTED_CHARTER_SHA in str(owner.get("role", "")) and
            ACCEPTED_CHARTER_SHA in str(owner.get("authority", "")) and
            "owner" in str(owner.get("authority", "")).lower(),
            "OWNER_IDENTITY_OR_CHARTER_ROLE_INVALID")
    stamp = d.get("decided_at_utc") or d.get("decision_timestamp_utc")
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        require(parsed.tzinfo is not None and parsed.utcoffset().total_seconds() == 0 and
                parsed <= datetime.now(timezone.utc), "OWNER_TIMESTAMP_INVALID")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ReconciliationBlocked("OWNER_TIMESTAMP_INVALID") from exc
    expected_operation = POLICY_OPERATION if kind == KINDS[0] else SOURCE_OPERATION
    require(kind in KINDS[:2] and scope.get("operation") == expected_operation and
            scope.get("scope_class") == "ADMINISTRATIVE_ONLY" and
            scope.get("fixture_only") is False and
            scope.get("production_authority_granted") is False and
            scope.get("base_sequence") == BASE_SEQUENCE and
            scope.get("base_head") == BASE_HEAD and
            scope.get("base_files_sha256") == BASE_FILES_SHA and
            scope.get("gap") == GAP and scope.get("historical_payload_verified") is False,
            "OWNER_SCOPE_INVALID")
    for field in ("permit_issuance_authorized", "lease_activation_authorized",
                  "worker_launch_authorized", "reconstruction_authorized",
                  "publication_authorized", "live_production_authorized",
                  "execution_authority_granted", "phase_journal_activation"):
        require(scope.get(field) is False, "UNSUPPORTED_EXECUTION_AUTHORITY:" + field)
    if kind == KINDS[1]:
        require(isinstance(scope.get("runtime_sources"), dict) and
                SHA.fullmatch(str(scope.get("runtime_source_set_sha256", ""))) and
                scope.get("runtime_source_set_sha256") == digest(scope["runtime_sources"]) and
                SHA.fullmatch(str(scope.get("prior_decision_sha256", ""))),
                "SOURCE_QUALIFICATION_BINDING_INVALID")
    require(isinstance(d.get("decision_id"), str) and d["decision_id"].strip(),
            "OWNER_DECISION_ID_INVALID")
    references = {}
    for item in scope.get("evidence", []):
        require(isinstance(item, dict) and isinstance(item.get("path"), str) and
                SHA.fullmatch(str(item.get("sha256", ""))), "OWNER_EVIDENCE_SCHEMA_INVALID")
        references[item["path"]] = item["sha256"]
    for relative, expected in scope.get("source_sha256", {}).items():
        require(SHA.fullmatch(str(expected)), "OWNER_SOURCE_HASH_INVALID")
        references[relative] = expected
    for relative, expected in scope.get("runtime_sources", {}).items():
        require(SHA.fullmatch(str(expected)), "OWNER_RUNTIME_HASH_INVALID")
        references[relative] = expected
    for relative, expected in references.items():
        evidence = (repo / relative).resolve()
        require(evidence.is_relative_to(repo) and evidence != repo and
                not evidence.is_symlink() and evidence.is_file() and sha(evidence) == expected,
                "OWNER_DECISION_EVIDENCE_HASH_MISMATCH:" + relative)
    if kind == KINDS[0]:
        require(scope.get("artifact_paths") and POLICY_PATH in scope["artifact_paths"] and
                references.get(POLICY_PATH) == sha(repo / POLICY_PATH),
                "POLICY_ARTIFACT_BINDING_INVALID")
    if kind == KINDS[1]:
        validation = d.get("validation", {})
        require(isinstance(scope.get("source_sha256"), dict) and scope["source_sha256"] and
                isinstance(validation, dict) and
                SHA.fullmatch(str(validation.get("automated_result_sha256", ""))) and
                SHA.fullmatch(str(validation.get("separate_technical_review_sha256", ""))) and
                validation["automated_result_sha256"] in references.values() and
                validation["separate_technical_review_sha256"] in references.values(),
                "SOURCE_VALIDATION_EVIDENCE_BINDING_INVALID")
    return d


def validate_recovery_bootstrap_pair(policy_path, source_path, *, repo=ROOT,
                                     fixture_root_path=None):
    """Read-only preflight for the separate policy and source decisions."""
    policy = validate_owner_decision_record(policy_path, KINDS[0], repo=repo,
                                            fixture_root_path=fixture_root_path)
    source = validate_owner_decision_record(source_path, KINDS[1], repo=repo,
                                            fixture_root_path=fixture_root_path)
    require(source.get("scope", {}).get("prior_decision_sha256") == policy["record_sha256"],
            "POLICY_SOURCE_ANCESTRY_INVALID")
    require(policy.get("decision_id") != source.get("decision_id"),
            "OWNER_DECISION_ID_COLLISION")
    require(source["scope"].get("runtime_sources") == policy["scope"].get("runtime_sources"),
            "POLICY_SOURCE_BINDING_MISMATCH")
    if fixture_root_path is not None:
        # Fixture owner records carry test identities and cannot be mistaken
        # for a real owner decision.
        require(policy["scope"].get("fixture_only") is True and
                source["scope"].get("fixture_only") is True,
                "FIXTURE_PAIR_REQUIRED")
    else:
        require(policy["scope"].get("fixture_only") is False and
                source["scope"].get("fixture_only") is False,
                "FIXTURE_DECISION_NOT_PRODUCTION_AUTHORITY")
    return {"policy": policy, "source": source,
            "policy_physical_sha256": sha(policy_path),
            "source_physical_sha256": sha(source_path),
            "historical_payload_verified": False,
            "production_authority_granted": False}


def _events(decision, path, first, previous, stamp):
    kind = decision["decision_type"]
    gate = GATES[KINDS.index(kind)]
    result = []
    for index, event_type in enumerate(EVENTS):
        seq = first + index
        event = {"record_type": "SUSTAIN103_RECONCILIATION_FIXTURE_EVENT_V100",
                 "fixture_only": True, "sequence": seq,
                 "event_id": digest([decision["record_sha256"], seq, event_type])[:32],
                 "event_type": event_type, "gate_id": gate, "decision_type": kind,
                 "owner_decision_file": {"path": str(path), "sha256": sha(path)},
                 "owner_decision_record_sha256": decision["record_sha256"],
                 "occurred_at_utc": stamp, "historical_payload_verified": False,
                 "previous_record_sha256": previous, "record_sha256": None}
        event["record_sha256"] = digest(event)
        result.append(event)
        previous = event["record_sha256"]
    return result


def verify_registry(registry, *, root):
    root = fixture_root(root)
    registry = confined(registry, root)
    base = legacy_registry(registry)
    rows = v102._event_files(registry)
    previous = BASE_HEAD
    suffix = []
    decisions = []
    for offset in range(0, len(rows) - BASE_SEQUENCE, 6):
        require(offset // 6 < len(KINDS), "UNAUTHORIZED_EXTRA_LIFECYCLE")
        group = rows[BASE_SEQUENCE + offset:BASE_SEQUENCE + offset + 6]
        require(len(group) == 6, "INCOMPLETE_LIFECYCLE")
        first = read(group[0][2]); ref = first.get("owner_decision_file", {})
        decision = owner_record(ref.get("path", ""), KINDS[offset // 6], root)
        require(sha(ref["path"]) == ref.get("sha256"), "OWNER_FILE_CHANGED")
        expected = _events(decision, Path(ref["path"]), BASE_SEQUENCE + offset + 1,
                           previous, first["occurred_at_utc"])
        for row, event in zip(group, expected):
            require(row[:2] == (event["sequence"], event["event_id"]) and
                    row[2].read_bytes() == canonical(event) + b"\n", "RECONCILIATION_EVENT_CHANGED")
        if decisions:
            require(decision["scope"].get("prior_decision_sha256") == decisions[-1]["record_sha256"],
                    "DECISION_ANCESTRY_INVALID")
        decisions.append(decision)
        suffix.extend(expected)
        previous = expected[-1]["record_sha256"]
    require(not list(registry.glob('.pending-*')), "PENDING_APPEND_REQUIRES_RECOVERY")
    if len(decisions) >= 2:
        require(decisions[1]['scope'].get('runtime_sources') and
                decisions[0]['scope'].get('runtime_sources') == decisions[1]['scope']['runtime_sources'],
                "POLICY_SOURCE_BINDING_MISMATCH")
    if len(decisions) == 3:
        check_lineage(decisions[2]['scope'])
    return {**base, "event_count": len(rows), "events": base['events'] + suffix,
            "head_sha256": previous, "pending_write_count": 0, "decisions": decisions,
            "forward_source_qualified": len(decisions) >= 2,
            "new_attempt_authorized": len(decisions) == 3,
            "historical_payload_verified": False}


def check_lineage(scope):
    require(scope.get('dates') == [DATE] and scope.get('max_attempts') == 1 and
            scope.get('retry_dates') == [] and scope.get('lineage_sequence') == 2 and
            scope.get('parent_attempt_ids') == [OLD_ATTEMPT, USED_ATTEMPT] and
            UUID.fullmatch(str(scope.get('attempt_id', ''))) and
            scope['attempt_id'] not in (OLD_ATTEMPT, USED_ATTEMPT) and
            re.fullmatch(r'[A-Za-z0-9_-]{1,24}', str(scope.get('batch_id', ''))) and
            scope['batch_id'] != 'sustain103-june27-canary', 'NEW_LINEAGE_INVALID')


def append_fixture_decision(registry, decision_path, *, root, inject=lambda stage: None):
    """No canonical write surface. Reuse accepted lock/publication primitives."""
    root = fixture_root(root)
    registry = confined(registry, root)
    with v102._local_guard:
        lock = v102._local_locks.setdefault(str(registry), __import__('threading').RLock())
    with lock:
        stream = v102._lock(registry / '.writer.lock')
        try:
            # Pending recovery is exact and requires this same decision.
            for pending in registry.glob('.pending-*.json'):
                event = read(pending)
                require(event.get('owner_decision_file', {}).get('path') == str(Path(decision_path).resolve()),
                        'CONFLICTING_PENDING_OWNER')
                target = registry / f"{event['sequence']:08d}_{event['event_id']}.json"
                require(pending.read_bytes() == canonical(event) + b'\n' and
                        event.get('record_sha256') == digest({**event, 'record_sha256': None}),
                        'PENDING_EVENT_CORRUPT')
                # The expected event is checked below before publication.
            rows = v102._event_files(registry)
            index = (len(rows) - BASE_SEQUENCE) // 6
            current = read(decision_path)
            kind = current.get('decision_type')
            require(kind in KINDS, 'DECISION_TYPE_INVALID')
            group_index = KINDS.index(kind)
            require(group_index <= index, 'GATE_SKIP_REJECTED')
            first = BASE_SEQUENCE + 6 * group_index
            if len(rows) > first + 6:
                completed = verify_registry(registry, root=root)
                accepted = completed['decisions'][group_index]
                requested = owner_record(decision_path, kind, root)
                require(accepted == requested, 'CONFLICTING_DECISION_REPLAY')
                return completed
            # Validate complete earlier groups without hiding this group's tail.
            if len(rows) == first and not list(registry.glob('.pending-*.json')):
                checked = verify_registry(registry, root=root)
            else:
                checked = legacy_registry(registry)
                # Existing group is reconstructed and compared byte-for-byte;
                # prior decision files are validated by recursive group scan.
                for gi in range(group_index):
                    old = read(rows[BASE_SEQUENCE + gi*6][2])
                    od = owner_record(old['owner_decision_file']['path'], KINDS[gi], root)
                    expected_prior = _events(od, Path(old['owner_decision_file']['path']),
                        BASE_SEQUENCE + gi*6 + 1, checked['head_sha256'], old['occurred_at_utc'])
                    for rr, ee in zip(rows[BASE_SEQUENCE+gi*6:BASE_SEQUENCE+(gi+1)*6], expected_prior):
                        require(rr[2].read_bytes() == canonical(ee)+b'\n', 'PRIOR_GROUP_CHANGED')
                    checked['head_sha256'] = expected_prior[-1]['record_sha256']
            decision_path = confined(decision_path, root)
            decision = owner_record(decision_path, kind, root)
            if group_index:
                previous_decision = read(rows[first - 6][2])['owner_decision_file']['path']
                require(decision['scope'].get('prior_decision_sha256') == read(previous_decision)['record_sha256'],
                        'DECISION_ANCESTRY_INVALID')
                if kind == KINDS[1]:
                    require(decision['scope'].get('runtime_sources') and
                            decision['scope']['runtime_sources'] == read(previous_decision)['scope'].get('runtime_sources'),
                            'POLICY_SOURCE_BINDING_MISMATCH')
            if kind == KINDS[2]:
                check_lineage(decision['scope'])
            existing = rows[first:]
            require(len(existing) <= 6, 'DUPLICATE_OR_CONFLICTING_DECISION')
            pending = list(registry.glob('.pending-*.json'))
            require(len(pending) <= 1, 'MULTIPLE_PENDING_RECORDS')
            stamp = read(existing[0][2])['occurred_at_utc'] if existing else (
                read(pending[0])['occurred_at_utc'] if pending else datetime.now(timezone.utc).isoformat())
            events = _events(decision, decision_path, first+1, checked['head_sha256'], stamp)
            for rr, event in zip(existing, events):
                require(rr[2].read_bytes() == canonical(event)+b'\n', 'CONFLICTING_DECISION_REPLAY')
            if pending:
                previous_event = events[len(existing)-1] if existing else None
                if previous_event and pending[0].name == '.pending-'+previous_event['event_id']+'.json':
                    require(pending[0].read_bytes() == canonical(previous_event)+b'\n', 'PENDING_EVENT_CONFLICT')
                    v102._publish(registry, previous_event)
                    pending = []
            if pending:
                event = events[len(existing)] if len(existing) < 6 else events[-1]
                require(pending[0].name == '.pending-'+event['event_id']+'.json' and
                        pending[0].read_bytes() == canonical(event)+b'\n', 'PENDING_EVENT_CONFLICT')
            for event in events[len(existing):]:
                v102._publish(registry, event, inject=inject)
            return verify_registry(registry, root=root)
        finally:
            v102._unlock(stream)


def append_fixture_bootstrap(registry, policy_path, source_path, *, root,
                             policy_inject=lambda stage: None,
                             source_inject=lambda stage: None):
    """Rehearse the two-decision bootstrap on a marked copy of the 78-event prefix.

    The accepted supplement does not authorize this recovery-policy gate in
    the canonical registry.  Accordingly this candidate exposes no canonical
    write target; both records and all events remain fixture-only here.
    """
    root = fixture_root(root)
    registry = confined(registry, root)
    checked = legacy_registry(registry)
    require(checked["event_count"] == BASE_SEQUENCE and
            checked["head_sha256"] == BASE_HEAD and
            checked["pending_write_count"] == 0 and
            checked["historical_payload_verified"] is False,
            "BOOTSTRAP_PREDECESSOR_INVALID")
    pair = validate_recovery_bootstrap_pair(policy_path, source_path, repo=ROOT,
                                            fixture_root_path=root)
    rows = v102._event_files(registry)
    if len(rows) >= BASE_SEQUENCE + 12:
        existing = verify_registry(registry, root=root)
        require(existing["event_count"] == BASE_SEQUENCE + 12 and
                [row["record_sha256"] for row in existing["decisions"][:2]] ==
                [pair["policy"]["record_sha256"], pair["source"]["record_sha256"]],
                "CONFLICTING_BOOTSTRAP_REPLAY")
        return {**existing, "bootstrap_decisions": pair,
                "canonical_write_performed": False, "fixture_only": True,
                "production_authority_granted": False}
    pending_paths = list(registry.glob(".pending-*.json"))
    if pending_paths:
        require(len(pending_paths) == 1, "MULTIPLE_PENDING_RECORDS")
        pending_event = read(pending_paths[0])
        pending_owner = pending_event.get("owner_decision_file", {}).get("path")
        source_resolving = pending_owner == str(Path(source_path).resolve())
        if source_resolving:
            require(len(rows) == BASE_SEQUENCE + 6, "SOURCE_PENDING_BEFORE_POLICY_ACCEPTED")
            first = read(rows[BASE_SEQUENCE][2])
            policy_ref = first.get("owner_decision_file", {})
            require(policy_ref.get("path") == str(Path(policy_path).resolve()) and
                    policy_ref.get("sha256") == sha(policy_path),
                    "POLICY_ACCEPTANCE_REQUIRED_BEFORE_SOURCE")
            expected_policy = _events(pair["policy"], Path(policy_path), BASE_SEQUENCE + 1,
                                      BASE_HEAD, first.get("occurred_at_utc"))
            for row, expected in zip(rows[BASE_SEQUENCE:BASE_SEQUENCE + 6], expected_policy):
                require(row[:2] == (expected["sequence"], expected["event_id"]) and
                        row[2].read_bytes() == canonical(expected) + b"\n",
                        "POLICY_ACCEPTANCE_REQUIRED_BEFORE_SOURCE")
            source_result = append_fixture_decision(registry, source_path, root=root,
                                                     inject=source_inject)
            require(source_result["event_count"] == BASE_SEQUENCE + 12 and
                    source_result["decisions"][1]["record_sha256"] == pair["source"]["record_sha256"] and
                    source_result["forward_source_qualified"] is True and
                    source_result["historical_payload_verified"] is False,
                    "SOURCE_QUALIFICATION_LIFECYCLE_INVALID")
            return {**source_result, "bootstrap_decisions": pair,
                    "canonical_write_performed": False, "fixture_only": True,
                    "production_authority_granted": False}
        require(pending_owner == str(Path(policy_path).resolve()), "CONFLICTING_PENDING_OWNER")
    policy_result = append_fixture_decision(registry, policy_path, root=root,
                                             inject=policy_inject)
    require(policy_result["event_count"] == BASE_SEQUENCE + 6 and
            policy_result["decisions"][0]["record_sha256"] == pair["policy"]["record_sha256"] and
            policy_result["forward_source_qualified"] is False,
            "POLICY_ACCEPTANCE_LIFECYCLE_INVALID")
    source_result = append_fixture_decision(registry, source_path, root=root,
                                             inject=source_inject)
    require(source_result["event_count"] == BASE_SEQUENCE + 12 and
            source_result["decisions"][1]["record_sha256"] == pair["source"]["record_sha256"] and
            source_result["forward_source_qualified"] is True and
            source_result["historical_payload_verified"] is False,
            "SOURCE_QUALIFICATION_LIFECYCLE_INVALID")
    return {**source_result, "bootstrap_decisions": pair,
            "canonical_write_performed": False, "fixture_only": True,
            "production_authority_granted": False}
