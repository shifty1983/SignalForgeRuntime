"""Two separate owner decisions for the frozen D1 EOD research release.

The production command is interactive. It records two immutable, separate
charter decisions and grants no execution, production, or workflow authority.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid
from typing import Callable

from tools.workflow.owner_authorization import owner_authorize_v100 as base

ROOT = Path(__file__).resolve().parents[3]
CHARTER_SHA = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
PACKAGE = Path("artifacts/current_run/554_prepare_d1_eod_owner_acceptance_session_v100")
POLICY_PATH = PACKAGE / "d1_eod_policy_acceptance_v100.json"
SOURCE_PATH = PACKAGE / "eod_replay_source_qualification_v100.json"
ISOLATED = PACKAGE / "fixtures"
FAMILY_NAMES = [
    "bear_call_credit_spread", "bear_put_debit_spread", "bull_call_debit_spread",
    "bull_put_credit_spread", "call_calendar", "call_diagonal", "iron_butterfly",
    "iron_condor", "long_call", "long_call_butterfly", "long_put",
    "long_put_butterfly", "long_straddle", "long_strangle", "put_calendar", "put_diagonal",
]

# Physical digests are pinned from the accepted 519/521 evidence on preparation.
EXPECTED = {
    "policy": {
        "artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/sixteen_family_eod_outcome_policy_report_v100.json": "ac603f99a4e2d81b005b934644cb71018fbf4b25425c0ff0e9a2e049bd5d7448",
        "artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/owner_decision_brief.md": "8222d3ed428b0e00405f4aa95969ffa01be8c06c282752d68fff657f9721a182",
        "artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/result_v100.json": "f81265e02bc79f3b7ccc8232910eabcdb65ce3daf8d663024cab32ece081e09a",
        "docs/recovery/signalforge_single_owner_governance_charter_v100.md": CHARTER_SHA,
        "artifacts/current_run/signalforge_single_owner_governance_charter_v100/charter_adoption_decision_v101.json": "f6466a54f4fbd9c5b7befd6508fb2dbb03bdf02675428e10b2d92d6d58e5a085",
    },
    "source": {
        "tools/workflow/research_v2/run_bounded_eod_outcome_observation_replay_v100.py": "2db13c1c46efde67af51e1b56de83c0ebd7d02f855575b93c50c51b4db8ef624",
        "tests/test_bounded_eod_replay_hash_scope_v100.py": "1144c8b3d4a844b9d25c1940ddfced58369263defe8552b86376da7d3b12ddb8",
        "artifacts/current_run/519_reconcile_eod_observation_bindings_v101/reconciliation_report_v101.json": "3b62d2250fc86cd5684fd6dc9670a9d83725469d7333b5c54292407b584f869f",
        "artifacts/current_run/519_reconcile_eod_observation_bindings_v101/replay_final/result_v100.json": "f6bb1106974025784943888344eb20d698783a56dcc8e27a46741678e8848a20",
        "artifacts/current_run/519_reconcile_eod_observation_bindings_v101/README.md": "5afc60af2b0e6581b2f3280087c6275a14b48e01d05f430793058a4aec16a272",
        "artifacts/current_run/554_prepare_d1_eod_owner_acceptance_session_v100/eod_replay_technical_review_v100.md": "6e47ea29ca47506a8f84efac09bc84fd2cb8e845cfc603849c95e4b7393e83f9",
        "artifacts/current_run/519_reconcile_eod_observation_bindings_v101/replay_final/2021-10-01/eod_observations_2021-10-04.jsonl.zst": "8cd5924e947bd1777f008f9cddf5f4bdc1f753b2ac6dd27253db247a351dd4b3",
        "artifacts/current_run/519_reconcile_eod_observation_bindings_v101/replay_final/2026-07-10/eod_observations_2026-07-13.jsonl.zst": "745dfcb15084412725b5c096e9d6cb6e2d55c474631b641d25770b292c1ab085",
        "artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/owner_decision_brief.md": "8222d3ed428b0e00405f4aa95969ffa01be8c06c282752d68fff657f9721a182",
        "artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/sixteen_family_eod_outcome_policy_report_v100.json": "ac603f99a4e2d81b005b934644cb71018fbf4b25425c0ff0e9a2e049bd5d7448",
        "artifacts/current_run/signalforge_single_owner_governance_charter_v100/charter_adoption_decision_v101.json": "f6466a54f4fbd9c5b7befd6508fb2dbb03bdf02675428e10b2d92d6d58e5a085",
        "docs/recovery/signalforge_single_owner_governance_charter_v100.md": CHARTER_SHA,
    },
}
POLICY_RULES = [
    "Retain every Stage 06 parent across all 16 listed families; population filtering is forbidden.",
    "D+1 is the next supported source-calendar trading session, not a 24-hour increment.",
    "Date-D EOD availability after the completed snapshot is an assumption; no historical arrival timestamps are claimed.",
    "Record each D+1 leg bid, ask, midpoint, quote age, source provenance, timestamp, and multileg synchronization.",
    "Keep premium-unit marks separate from dollar results; dollarize only with exact effective-dated contract authority.",
    "Retain explicit VALID, STALE, UNSYNCHRONIZED, MISSING, PARTIAL_STRUCTURE, CONTRACT_IDENTITY_UNRESOLVED, EXPIRATION_BOUNDARY, RIGHT_CENSORED, and COMPLETE_OUTCOME dispositions.",
    "Quote-side marks and modeled sides are observations/references, never fills, realized returns, or complete trade expectancy.",
    "Subsequent daily observations, management exit signals, hypothetical execution scenarios, and actual paper/broker executions have separate identities.",
    "Targets, stops, expiration, settlement, exercise, and assignment remain separate lifecycle research policies.",
]
LIMITS = [
    "Research policy/source qualification only; no production execution authority.",
    "No full-universe outcome materialization, expectancy training, ranking, portfolio selection, orders, or live trading.",
    "Stage 02-13, the 119832184-structure universe, 788-date campaign closure, and accepted historical evidence remain unchanged.",
    "The bounded replay is retrospective quote evidence, not actual execution or complete lifecycle performance.",
]
VALIDATION_COMMANDS = [
    ".venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q tests/test_eod_outcome_observation_v100.py tests/test_bounded_eod_replay_hash_scope_v100.py",
    ".venv/Scripts/python.exe -B compile-check for the exact replay CLI source",
    "Verify frozen source, focused test, reconciliation, two-era replay, and emitted quote artifact physical SHA-256 values",
]


class DecisionBlocked(RuntimeError):
    pass


def sha(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise DecisionBlocked("EVIDENCE_FILE_MISSING_OR_LINK:" + str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DecisionBlocked("EVIDENCE_JSON_INVALID:" + str(path)) from exc
    if not isinstance(value, dict):
        raise DecisionBlocked("EVIDENCE_JSON_INVALID:" + str(path))
    return value


def verify_evidence(repo: Path = ROOT, expected: dict | None = None) -> dict:
    expected = expected or EXPECTED
    adoption = base.verify_adoption(repo)
    if adoption.get("owner", {}).get("full_identity") != adoption.get("owner", {}).get("stable_owner_identifier"):
        raise DecisionBlocked("ADOPTED_OWNER_IDENTITY_INVALID")
    evidence = {}
    for decision_scope, paths in expected.items():
        evidence[decision_scope] = []
        for rel, digest in sorted(paths.items()):
            actual = sha(repo / Path(rel))
            if actual != digest:
                raise DecisionBlocked("PHYSICAL_EVIDENCE_HASH_MISMATCH:" + rel)
            evidence[decision_scope].append({"path": rel, "sha256": actual})
    policy = read_json(repo / "artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/sixteen_family_eod_outcome_policy_report_v100.json")
    if policy.get("recommended_primary_research_policy", {}).get("policy_id") != "D1_EOD_QUOTE_SIDE_MARK_V1":
        raise DecisionBlocked("POLICY_IDENTITY_MISMATCH")
    if policy.get("population", {}).get("families") != 16 or policy.get("population", {}).get("stage06_structures") != 119832184:
        raise DecisionBlocked("POLICY_POPULATION_BINDING_MISMATCH")
    report_families = {str(row.get("family")) for row in policy.get("current_exit_rule_mapping", {}).get("rows", [])}
    if report_families != set(FAMILY_NAMES):
        raise DecisionBlocked("POLICY_FAMILY_IDENTITY_MISMATCH")
    if policy.get("owner_decision_required", {}).get("single_decision") is None:
        raise DecisionBlocked("POLICY_DECISION_SCOPE_MISSING")
    replay = read_json(repo / "artifacts/current_run/519_reconcile_eod_observation_bindings_v101/replay_final/result_v100.json")
    if len(replay.get("date_results", [])) != 2:
        raise DecisionBlocked("TWO_ERA_REPLAY_EVIDENCE_REQUIRED")
    for row in replay["date_results"]:
        if row.get("bounded_candidate_rows_emitted") != 48 or row.get("candidate_count_verified", 0) <= 48:
            raise DecisionBlocked("BOUNDED_REPLAY_EVIDENCE_INVALID")
        if set(row.get("family_counts", {}).values()) != {3} or len(row.get("family_counts", {})) != 16:
            raise DecisionBlocked("FAMILY_COVERAGE_EVIDENCE_INVALID")
    reconciliation = read_json(repo / "artifacts/current_run/519_reconcile_eod_observation_bindings_v101/reconciliation_report_v101.json")
    if reconciliation.get("implementation", {}).get("new_source_qualification") is None:
        raise DecisionBlocked("SOURCE_QUALIFICATION_GAP_EVIDENCE_MISSING")
    return {"adoption": adoption, "evidence": evidence, "policy": policy, "replay": replay,
            "reconciliation": reconciliation}


def _canonical_digest(record: dict) -> str:
    return base.digest({**record, "record_sha256": None})


def _decision_id(decision_type: str) -> str:
    return f"D1_EOD_{decision_type}_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex}"


def build_record(scope: str, decision: str, identity: str, rationale: str, verified: dict, *, fixture: bool = False) -> dict:
    if scope not in ("policy", "source") or decision not in ("APPROVE", "REJECT") or not identity.strip() or not rationale.strip():
        raise DecisionBlocked("INCOMPLETE_OWNER_DECISION")
    decision_type = "POLICY_ACCEPTANCE" if scope == "policy" else "SOURCE_QUALIFICATION"
    operation = "ACCEPT_D1_EOD_QUOTE_SIDE_MARK_V1" if scope == "policy" else "QUALIFY_BOUNDED_EOD_REPLAY_HASH_SCOPE_CORRECTION_V100"
    if scope == "policy":
        artifact_paths = ["artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/sixteen_family_eod_outcome_policy_report_v100.json"]
        sources = {}
        release = {"id": "D1_EOD_QUOTE_SIDE_MARK_V1", "version": "1.0.0", "family_count": 16,
                   "families": FAMILY_NAMES, "population": 119832184}
        validation_sha = EXPECTED["policy"]["artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/result_v100.json"]
        review_sha = EXPECTED["policy"]["artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/owner_decision_brief.md"]
    else:
        artifact_paths = ["tools/workflow/research_v2/run_bounded_eod_outcome_observation_replay_v100.py",
                          "tests/test_bounded_eod_replay_hash_scope_v100.py"]
        sources = {item["path"]: item["sha256"] for item in verified["evidence"][scope] if item["path"] in artifact_paths}
        release = {"id": "BOUNDED_EOD_REPLAY_HASH_SCOPE_CORRECTION_V100", "source_count": 2,
                   "source_identity": "exact physical hashes of replay CLI and focused hash-scope test"}
        validation_sha = EXPECTED["source"]["artifacts/current_run/519_reconcile_eod_observation_bindings_v101/reconciliation_report_v101.json"]
        review_sha = EXPECTED["source"]["artifacts/current_run/554_prepare_d1_eod_owner_acceptance_session_v100/eod_replay_technical_review_v100.md"]
    role = "SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER" if scope == "source" else "SYSTEM_OWNER"
    owner = {"full_identity": identity,
             "authority": "ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY" if fixture else
             f"{role} under adopted charter SHA-256 {CHARTER_SHA}"}
    rec = {
        "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION", "record_version": "v100",
        "decision_id": _decision_id(decision_type), "decision_type": decision_type, "decision": decision,
        "owner": owner, "decided_at_utc": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "scope": {"operation": operation, "release_identity": release, "artifact_paths": artifact_paths,
                  "source_sha256": sources, "evidence": verified["evidence"][scope],
                  "policy_rules": POLICY_RULES if scope == "policy" else [], "limits_and_exclusions": LIMITS},
        "validation": {"commands": [] if scope == "policy" else VALIDATION_COMMANDS,
                       "interpreter": f"{sys.executable} ({sys.version.split()[0]})",
                       "automated_result_sha256": validation_sha,
                       "separate_technical_review_sha256": review_sha},
        "rationale": rationale.strip(), "supersedes_decision_id": None, "record_sha256": None,
        "fixture_only": fixture,
    }
    rec["record_sha256"] = _canonical_digest(rec)
    return rec


def validate_record(record: dict, scope: str, verified: dict, *, fixture: bool = False) -> None:
    decision_type = "POLICY_ACCEPTANCE" if scope == "policy" else "SOURCE_QUALIFICATION"
    id_prefix = "D1_EOD_POLICY_ACCEPTANCE_" if scope == "policy" else "D1_EOD_SOURCE_QUALIFICATION_"
    if (record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
            record.get("record_version") != "v100" or record.get("decision_type") != decision_type or
            record.get("decision") not in ("APPROVE", "REJECT") or
            not str(record.get("decision_id", "")).startswith(id_prefix)):
        raise DecisionBlocked("DECISION_TYPE_OR_CHOICE_INVALID")
    expected = build_record(scope, record.get("decision"), record.get("owner", {}).get("full_identity", ""),
                            record.get("rationale", ""), verified, fixture=fixture)
    if (record.get("scope") != expected.get("scope") or
            record.get("validation") != expected.get("validation") or
            record.get("scope", {}).get("evidence") != verified["evidence"][scope]):
        raise DecisionBlocked("DECISION_EVIDENCE_BINDING_INVALID")
    if record.get("scope", {}).get("limits_and_exclusions") != LIMITS:
        raise DecisionBlocked("DECISION_LIMITS_INVALID")
    if not record.get("rationale", "").strip() or record.get("record_sha256") != _canonical_digest(record):
        raise DecisionBlocked("DECISION_INCOMPLETE_OR_DIGEST_INVALID")
    try:
        decided = dt.datetime.fromisoformat(str(record.get("decided_at_utc", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        raise DecisionBlocked("DECISION_TIMESTAMP_INVALID") from exc
    if decided.tzinfo != dt.timezone.utc or not re.fullmatch(re.escape(id_prefix) + r"[0-9]{8}T[0-9]{6}Z_[0-9a-f]{32}", record["decision_id"]):
        raise DecisionBlocked("DECISION_ID_OR_TIMESTAMP_INVALID")
    if record.get("fixture_only") is not fixture:
        raise DecisionBlocked("FIXTURE_AUTHORITY_MISMATCH")
    if fixture:
        if record.get("owner", {}).get("authority") != "ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY":
            raise DecisionBlocked("FIXTURE_OWNER_AUTHORITY_INVALID")
    else:
        role = "SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER" if scope == "source" else "SYSTEM_OWNER"
        if (record.get("owner", {}).get("full_identity") != verified["adoption"]["owner"]["full_identity"] or
                record.get("owner", {}).get("authority") != f"{role} under adopted charter SHA-256 {CHARTER_SHA}"):
            raise DecisionBlocked("OWNER_IDENTITY_MISMATCH")


def publish(path: Path, record: dict, scope: str, verified: dict, *, fixture: bool) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".pending")
    if path.exists():
        existing_bytes = path.read_bytes()
        current = json.loads(existing_bytes.decode("utf-8"))
        validate_record(current, scope, verified, fixture=fixture)
        canonical_existing = (json.dumps(current, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")
        if existing_bytes != canonical_existing:
            raise DecisionBlocked("EXISTING_DECISION_PHYSICAL_ENCODING_INVALID")
        if current == record or current.get("record_sha256"):
            return {"status": "EXISTING_IMMUTABLE_DECISION_PRESERVED", "path": str(path), "sha256": sha(path)}
        raise DecisionBlocked("DUPLICATE_DECISION_PUBLICATION_REJECTED")
    payload = (json.dumps(record, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")
    if pending.exists():
        pending_payload = pending.read_bytes()
        existing = json.loads(pending_payload.decode("utf-8"))
        validate_record(existing, scope, verified, fixture=fixture)
        if pending_payload != (json.dumps(existing, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii"):
            raise DecisionBlocked("PENDING_DECISION_PHYSICAL_ENCODING_INVALID")
        base.atomic_move_no_replace_write_through(pending, path)
        if sha(path) != hashlib.sha256(pending_payload).hexdigest():
            raise DecisionBlocked("RECOVERED_DECISION_PHYSICAL_HASH_INVALID")
        return {"status": "INTERRUPTED_OWNER_DECISION_RECOVERED", "path": str(path), "sha256": sha(path),
                "record_sha256": existing["record_sha256"]}
    else:
        base.write_exclusive_durable(pending, payload)
        base.atomic_move_no_replace_write_through(pending, path)
    if sha(path) != hashlib.sha256(payload).hexdigest():
        raise DecisionBlocked("PUBLISHED_DECISION_PHYSICAL_HASH_INVALID")
    return {"status": "OWNER_DECISION_RECORDED_FIXTURE_ONLY" if fixture else "OWNER_DECISION_RECORDED",
            "path": str(path), "sha256": sha(path), "record_sha256": record["record_sha256"]}


def _owner_prompt(scope: str, expected_identity: str, input_fn: Callable[[str], str], *, fixture: bool) -> tuple[str, str, str]:
    identity = input_fn(f"Enter adopted System Owner identity exactly ({expected_identity}): ").strip()
    if not identity or identity != expected_identity:
        raise DecisionBlocked("OWNER_IDENTITY_ATTESTATION_MISMATCH")
    kind = "POLICY_ACCEPTANCE" if scope == "policy" else "SOURCE_QUALIFICATION"
    answer = input_fn(f"Type exactly APPROVE {kind} or REJECT {kind}: ").strip()
    if answer not in (f"APPROVE {kind}", f"REJECT {kind}"):
        raise DecisionBlocked("EXPLICIT_DECISION_REQUIRED")
    rationale = input_fn("Enter this decision's rationale: ").strip()
    if not rationale:
        raise DecisionBlocked("OWNER_RATIONALE_REQUIRED")
    return identity, answer.split()[0], rationale


def run_session(*, fixture_root: Path | None = None, input_fn: Callable[[str], str] = input) -> dict:
    verified = verify_evidence(ROOT)
    fixture = fixture_root is not None
    if fixture:
        root = Path(fixture_root).resolve()
        allowed = (ROOT / ISOLATED).resolve()
        if allowed not in root.parents or root.name == "":
            raise DecisionBlocked("FIXTURE_ROOT_OUTSIDE_ISOLATED_AUTHORITY")
        marker = read_json(root / "d1_eod_fixture_marker.json")
        if marker.get("fixture_only") is not True or marker.get("path") != root.name:
            raise DecisionBlocked("FIXTURE_MARKER_INVALID")
    else:
        root = ROOT / PACKAGE
    print("D1 EOD policy acceptance and bounded replay source qualification")
    print("Charter authorizes separate POLICY_ACCEPTANCE and SOURCE_QUALIFICATION decisions.")
    print("Policy: D1_EOD_QUOTE_SIDE_MARK_V1; 16 families; 119832184 parents.")
    print("Source: BOUNDED_EOD_REPLAY_HASH_SCOPE_CORRECTION_V100; exact two-file source release.")
    print("Policy specification sha256=" + EXPECTED["policy"]["artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/sixteen_family_eod_outcome_policy_report_v100.json"])
    print("Policy owner brief sha256=" + EXPECTED["policy"]["artifacts/current_run/521_reconcile_sixteen_family_eod_outcome_policy_v100/owner_decision_brief.md"])
    print("Replay CLI sha256=" + EXPECTED["source"]["tools/workflow/research_v2/run_bounded_eod_outcome_observation_replay_v100.py"])
    print("Focused hash-scope test sha256=" + EXPECTED["source"]["tests/test_bounded_eod_replay_hash_scope_v100.py"])
    print("Replay validation report sha256=" + EXPECTED["source"]["artifacts/current_run/519_reconcile_eod_observation_bindings_v101/reconciliation_report_v101.json"])
    print("Separate technical review sha256=" + EXPECTED["source"]["artifacts/current_run/554_prepare_d1_eod_owner_acceptance_session_v100/eod_replay_technical_review_v100.md"])
    print("No full-universe evaluation, production execution, portfolio selection, or trading authority.")
    decisions = []
    identity_expected = "ISOLATED TEST OWNER" if fixture else verified["adoption"]["owner"]["full_identity"]
    for scope, filename in (("policy", "d1_eod_policy_acceptance_v100.json"), ("source", "eod_replay_source_qualification_v100.json")):
        destination = root / filename
        if destination.exists():
            existing = read_json(destination)
            validate_record(existing, scope, verified, fixture=fixture)
            expected_bytes = (json.dumps(existing, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")
            if destination.read_bytes() != expected_bytes:
                raise DecisionBlocked("EXISTING_DECISION_PHYSICAL_ENCODING_INVALID")
            decisions.append({"status": "EXISTING_IMMUTABLE_DECISION_PRESERVED", "path": str(destination), "sha256": sha(destination)})
            continue
        if destination.with_name(destination.name + ".pending").exists():
            pending = read_json(destination.with_name(destination.name + ".pending"))
            validate_record(pending, scope, verified, fixture=fixture)
            pending_bytes = destination.with_name(destination.name + ".pending").read_bytes()
            if pending_bytes != (json.dumps(pending, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii"):
                raise DecisionBlocked("PENDING_DECISION_PHYSICAL_ENCODING_INVALID")
            base.atomic_move_no_replace_write_through(destination.with_name(destination.name + ".pending"), destination)
            if sha(destination) != hashlib.sha256(pending_bytes).hexdigest():
                raise DecisionBlocked("RECOVERED_DECISION_PHYSICAL_HASH_INVALID")
            decisions.append({"status": "INTERRUPTED_OWNER_DECISION_RECOVERED", "path": str(destination), "sha256": sha(destination)})
            continue
        identity, choice, rationale = _owner_prompt(scope, identity_expected, input_fn, fixture=fixture)
        if fixture:
            record = build_record(scope, choice, identity, rationale, verified, fixture=True)
        else:
            record = build_record(scope, choice, identity, rationale, verified)
        verify_evidence(ROOT)
        decisions.append(publish(root / filename, record, scope, verified, fixture=fixture))
    return {"decisions": decisions, "fixture_only": fixture, "workflow_pointer_changed": False,
            "production_authority_granted": False, "full_universe_materialization_authorized": False}


def verify_decisions(root: Path = ROOT / PACKAGE, *, fixture: bool = False) -> dict:
    verified = verify_evidence(ROOT)
    out = {}
    for scope, filename in (("policy", "d1_eod_policy_acceptance_v100.json"), ("source", "eod_replay_source_qualification_v100.json")):
        path = Path(root) / filename
        rec = read_json(path)
        validate_record(rec, scope, verified, fixture=fixture)
        if path.read_bytes() != (json.dumps(rec, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii"):
            raise DecisionBlocked("DECISION_PHYSICAL_ENCODING_INVALID")
        out[scope] = {"decision": rec["decision"], "decision_id": rec["decision_id"], "record_sha256": rec["record_sha256"], "physical_sha256": sha(path)}
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Interactive two-decision D1 EOD owner session")
    parser.add_argument("action", choices=("record", "verify"))
    parser.add_argument("--fixture-root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "record":
            if args.fixture_root:
                if os.environ.get("SIGNALFORGE_FIXTURE_SCRIPTED_INPUT") != "1":
                    raise DecisionBlocked("FIXTURE_INTERACTION_MODE_NOT_ENABLED")
                result = run_session(fixture_root=args.fixture_root)
            else:
                if not sys.stdin.isatty() or not sys.stdout.isatty():
                    raise DecisionBlocked("OWNER_INTERACTIVE_CONSOLE_REQUIRED")
                result = run_session()
        else:
            if args.fixture_root and os.environ.get("SIGNALFORGE_FIXTURE_SCRIPTED_INPUT") != "1":
                raise DecisionBlocked("FIXTURE_INTERACTION_MODE_NOT_ENABLED")
            root = args.fixture_root or (ROOT / PACKAGE)
            result = verify_decisions(root, fixture=bool(args.fixture_root))
        print(json.dumps(result, sort_keys=True))
        return 0
    except (DecisionBlocked, OSError, ValueError) as exc:
        print("D1_EOD_OWNER_SESSION_BLOCKED:" + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
