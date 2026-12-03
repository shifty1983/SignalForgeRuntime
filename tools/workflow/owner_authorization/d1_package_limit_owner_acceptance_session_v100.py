"""Interactive owner acceptance for the bounded D1 package-limit research release."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Callable

from tools.workflow.owner_authorization import owner_authorize_v100 as base
from tools.workflow.owner_authorization import d1_eod_asof_owner_acceptance_session_v101 as d1

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = Path("artifacts/current_run/559_d1_package_limit_modeled_fill_research_v100")
SESSION_PACKAGE = Path("artifacts/current_run/560_prepare_d1_package_limit_owner_acceptance_v100")
MANIFEST = SESSION_PACKAGE / "owner_acceptance_evidence_manifest_v100.json"
MANIFEST_SHA256 = "2841924fd5eabe1a229fed834b39892c550e26d242fb05b64df797df82463a8a"
CHARTER_SHA256 = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
POLICY_FILE = "d1_package_limit_policy_acceptance_v100.json"
SOURCE_FILE = "d1_package_limit_source_qualification_v100.json"
POLICY_ID = "D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_V1"
POLICY_VERSION = "1.0.0"
SOURCE_ID = "D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_V100"
SOURCE_VERSION = "1.0.0"
PARENT_UNIVERSE = 119_832_184
LIMITS = [
    "Research-only modeled fills; no actual paper or broker execution, actual fills, or realized P&L claims.",
    "No empirically calibrated next-session fill probability; fill-rate values are sensitivity assumptions only.",
    "No full-universe materialization, expectancy training, production ranking, portfolio selection, paper orders, or trading.",
    "The Stage 06 parent universe of 119832184 structures and all accepted historical artifacts remain unchanged.",
    "D+1 snapshot crossing is not an observed fill; a single snapshot cannot establish intraday touch or prove nonfill.",
]


class AcceptanceBlocked(RuntimeError):
    pass


def file_sha(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise AcceptanceBlocked("EVIDENCE_MISSING_OR_LINK:" + str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise AcceptanceBlocked("EVIDENCE_JSON_INVALID:" + str(path)) from exc
    if not isinstance(value, dict):
        raise AcceptanceBlocked("EVIDENCE_JSON_INVALID:" + str(path))
    return value


def canonical_digest(value: dict) -> str:
    return base.digest({**value, "record_sha256": None})


def verify_evidence(repo: Path = ROOT) -> dict:
    repo = Path(repo).resolve()
    adopted = base.verify_adoption(repo)
    charter_text = (repo / base.CHARTER_PATH).read_text(encoding="utf-8")
    if "SOURCE_QUALIFICATION | POLICY_ACCEPTANCE" not in charter_text:
        raise AcceptanceBlocked("CHARTER_DECISION_TYPES_NOT_AUTHORIZED")
    if adopted.get("owner", {}).get("full_identity") != adopted.get("owner", {}).get("stable_owner_identifier"):
        raise AcceptanceBlocked("ADOPTED_OWNER_IDENTITY_INVALID")

    # Verify the two required predecessor decisions independently through the accepted action.
    prior = d1.verify_decisions(repo)
    if prior.get("policy", {}).get("decision") != "APPROVE" or prior.get("source", {}).get("decision") != "APPROVE":
        raise AcceptanceBlocked("D1_EOD_V1_1_POLICY_AND_SOURCE_APPROVAL_REQUIRED")

    manifest_path = repo / MANIFEST
    if file_sha(manifest_path) != MANIFEST_SHA256:
        raise AcceptanceBlocked("OWNER_EVIDENCE_MANIFEST_HASH_MISMATCH")
    manifest = read_json(manifest_path)
    if manifest.get("artifact_type") != "d1_package_limit_owner_acceptance_evidence_manifest_v100":
        raise AcceptanceBlocked("OWNER_EVIDENCE_MANIFEST_IDENTITY_INVALID")
    if manifest.get("charter_sha256") != CHARTER_SHA256 or manifest.get("parent_universe") != PARENT_UNIVERSE:
        raise AcceptanceBlocked("CHARTER_OR_PARENT_UNIVERSE_BINDING_INVALID")

    verified_files = {}
    for rel, expected in manifest.get("files", {}).items():
        actual = file_sha(repo / rel)
        if actual != expected:
            raise AcceptanceBlocked("PHYSICAL_EVIDENCE_HASH_MISMATCH:" + rel)
        verified_files[rel] = actual
    policy = read_json(repo / PACKAGE / "result_v100.json")
    validation = read_json(repo / PACKAGE / "validation_v100.json")
    readiness = read_json(repo / SESSION_PACKAGE / "result_v100.json")
    if (readiness.get("decision") != "D1_PACKAGE_LIMIT_OWNER_ACCEPTANCE_SESSION_READY" or
            readiness.get("owner_decisions_created") is not False or
            readiness.get("bounded_evidence", {}).get("candidate_count") != 96 or
            readiness.get("bounded_evidence", {}).get("scenario_count") != 480):
        raise AcceptanceBlocked("OWNER_SESSION_READINESS_RESULT_INVALID")
    policy_file = manifest.get("policy", {}).get("path", "")
    predecessor = manifest.get("predecessor_decisions", {})
    for rel, previous in predecessor.items():
        record = read_json(repo / Path(previous["path"]))
        if (record.get("decision") != "APPROVE" or record.get("decision_id") != previous.get("decision_id") or
                record.get("record_sha256") != previous.get("record_sha256") or
                verified_files.get(previous["path"]) != previous.get("physical_sha256")):
            raise AcceptanceBlocked("D1_EOD_PREDECESSOR_DECISION_BINDING_INVALID:" + rel)
    package_manifest = read_json(repo / PACKAGE / "evidence_manifest_v100.json")
    if (manifest.get("policy", {}).get("policy_id") != "D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_V1" or
            manifest.get("policy", {}).get("version") != "1.0.0" or
            verified_files.get(policy_file) != manifest.get("policy", {}).get("sha256") or
            manifest.get("candidate_input_sha256") != package_manifest.get("candidate_input_sha256")):
        raise AcceptanceBlocked("POLICY_OR_INPUT_HASH_BINDING_INVALID")
    for rel, expected in package_manifest.get("files", {}).items():
        if verified_files.get(rel) != expected:
            raise AcceptanceBlocked("PACKAGE_559_PHYSICAL_IDENTITY_CHANGED:" + rel)
    if (verified_files.get(manifest["source_release"]["technical_review_path"]) != manifest["source_release"].get("technical_review_sha256") or
            verified_files.get(manifest["source_release"]["validation_result_path"]) != manifest["source_release"].get("validation_result_sha256")):
        raise AcceptanceBlocked("SOURCE_REVIEW_OR_VALIDATION_HASH_BINDING_INVALID")
    fixture_validation = read_json(repo / manifest["source_release"]["validation_result_path"])
    if fixture_validation.get("status") != "PASS" or fixture_validation.get("passed") != 5:
        raise AcceptanceBlocked("OWNER_FIXTURE_VALIDATION_NOT_PASSED")
    if (policy.get("decision") != "D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_READY" or
            policy.get("candidate_count") != 96 or policy.get("scenario_count") != 480 or
            policy.get("parent_universe_preserved") != PARENT_UNIVERSE or
            policy.get("activation_status") != "PREPARED_NOT_AUTHORIZED"):
        raise AcceptanceBlocked("BOUNDED_RESULT_IDENTITY_OR_SCOPE_INVALID")
    if validation.get("candidate_count") != 96 or validation.get("scenario_cases") != 480:
        raise AcceptanceBlocked("BOUNDED_VALIDATION_SCOPE_INVALID")
    if validation.get("quote_cost_parity", {}).get("passed") is not True or validation["quote_cost_parity"].get("scenario_comparisons") != 415:
        raise AcceptanceBlocked("EXECUTION_COST_PARITY_NOT_PASSED")
    if policy.get("policy_acceptance") != "NOT_RECORDED":
        raise AcceptanceBlocked("PACKAGE_559_OWNER_DECISION_STATE_CHANGED")

    source_paths = manifest.get("source_release", {}).get("source_paths", [])
    if len(source_paths) != 4:
        raise AcceptanceBlocked("SOURCE_RELEASE_INVENTORY_INCOMPLETE")
    return {"adoption": adopted, "manifest": manifest, "files": verified_files,
            "prior_d1_decisions": prior, "result": policy, "validation": validation}


def _evidence_rows(verified: dict, decision: str) -> list[dict]:
    manifest = verified["manifest"]
    keys = manifest["decision_bindings"][decision]
    return [{"path": path, "sha256": verified["files"][path]} for path in keys]


def build_record(kind: str, choice: str, identity: str, rationale: str, verified: dict, *, fixture: bool = False) -> dict:
    if kind not in ("policy", "source") or choice not in ("APPROVE", "REJECT") or not identity.strip() or not rationale.strip():
        raise AcceptanceBlocked("INCOMPLETE_OWNER_DECISION")
    policy_decision = kind == "policy"
    decision_type = "POLICY_ACCEPTANCE" if policy_decision else "SOURCE_QUALIFICATION"
    evidence = _evidence_rows(verified, "policy_evidence" if policy_decision else "source_evidence")
    sources = {} if policy_decision else {row["path"]: row["sha256"] for row in evidence if row["path"] in verified["manifest"]["source_release"]["source_paths"]}
    release = ({"policy_id": POLICY_ID, "version": POLICY_VERSION,
                "physical_sha256": verified["manifest"]["policy"]["sha256"],
                "parent_universe": PARENT_UNIVERSE, "candidate_count": 96, "scenario_count": 480}
               if policy_decision else
               {"source_id": SOURCE_ID, "version": SOURCE_VERSION,
                "source_count": 4, "sources": [{"path": p, "sha256": verified["files"][p]}
                                                  for p in verified["manifest"]["source_release"]["source_paths"]]})
    operation = "ACCEPT_D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_V1" if policy_decision else "QUALIFY_D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_V100"
    review_sha = verified["manifest"]["source_release"]["technical_review_sha256"]
    validation_sha = verified["files"]["artifacts/current_run/559_d1_package_limit_modeled_fill_research_v100/validation_v100.json"]
    owner_authority = "ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY" if fixture else (("SYSTEM_OWNER" if policy_decision else "SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER") + f" under adopted charter SHA-256 {CHARTER_SHA256}")
    record = {
        "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION", "record_version": "v100",
        "decision_id": f"D1_PACKAGE_LIMIT_{decision_type}_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex}",
        "decision_type": decision_type, "decision": choice,
        "owner": {"full_identity": identity, "authority": owner_authority},
        "decided_at_utc": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "scope": {"operation": operation, "release_identity": release,
                  "artifact_paths": [x["path"] for x in evidence], "source_sha256": sources,
                  "evidence": evidence, "limits_and_exclusions": LIMITS},
        "validation": {"commands": verified["manifest"]["source_release"]["validation_commands"],
                       "interpreter": f"{sys.executable} ({sys.version.split()[0]})",
                       "automated_result_sha256": validation_sha,
                       "separate_technical_review_sha256": review_sha},
        "rationale": rationale.strip(), "supersedes_decision_id": None,
        "record_sha256": None, "fixture_only": fixture,
    }
    record["record_sha256"] = canonical_digest(record)
    return record


def validate_record(record: dict, kind: str, verified: dict, *, fixture: bool = False) -> None:
    decision_type = "POLICY_ACCEPTANCE" if kind == "policy" else "SOURCE_QUALIFICATION"
    prefix = f"D1_PACKAGE_LIMIT_{decision_type}_"
    if (record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
            record.get("record_version") != "v100" or record.get("decision_type") != decision_type or
            record.get("decision") not in ("APPROVE", "REJECT") or
            not re.fullmatch(re.escape(prefix) + r"[0-9]{8}T[0-9]{6}Z_[0-9a-f]{32}", str(record.get("decision_id", "")))):
        raise AcceptanceBlocked("DECISION_TYPE_OR_ID_INVALID")
    if not record.get("rationale", "").strip() or record.get("record_sha256") != canonical_digest(record):
        raise AcceptanceBlocked("DECISION_INCOMPLETE_OR_DIGEST_INVALID")
    expected = build_record(kind, record["decision"], record.get("owner", {}).get("full_identity", ""), record["rationale"], verified, fixture=fixture)
    if record.get("scope") != expected["scope"] or record.get("validation") != expected["validation"]:
        raise AcceptanceBlocked("DECISION_EVIDENCE_BINDING_INVALID")
    try:
        stamp = dt.datetime.fromisoformat(str(record.get("decided_at_utc", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        raise AcceptanceBlocked("DECISION_TIME_INVALID") from exc
    if stamp.tzinfo != dt.timezone.utc or record.get("fixture_only") is not fixture:
        raise AcceptanceBlocked("DECISION_TIME_OR_FIXTURE_SCOPE_INVALID")
    expected_identity = "ISOLATED TEST OWNER" if fixture else verified["adoption"]["owner"]["full_identity"]
    if record.get("owner", {}).get("full_identity") != expected_identity:
        raise AcceptanceBlocked("OWNER_IDENTITY_MISMATCH")
    expected_authority = "ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY" if fixture else (("SYSTEM_OWNER" if kind == "policy" else "SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER") + f" under adopted charter SHA-256 {CHARTER_SHA256}")
    if record.get("owner", {}).get("authority") != expected_authority:
        raise AcceptanceBlocked("OWNER_AUTHORITY_MISMATCH")


def _decision_root(fixture_root: Path | None) -> tuple[Path, bool]:
    if fixture_root is None:
        return ROOT / SESSION_PACKAGE / "owner_decisions_v100", False
    root = Path(fixture_root).resolve()
    allowed = (ROOT / SESSION_PACKAGE / "fixtures").resolve()
    if root != allowed and allowed not in root.parents:
        raise AcceptanceBlocked("FIXTURE_ROOT_OUTSIDE_PACKAGE")
    marker = read_json(root / "d1_package_limit_owner_fixture_marker_v100.json")
    if marker.get("fixture_only") is not True or marker.get("path") != root.name:
        raise AcceptanceBlocked("FIXTURE_MARKER_INVALID")
    return root, True


def _publish(path: Path, record: dict, kind: str, verified: dict, fixture: bool) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".pending")
    payload = (json.dumps(record, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")
    if path.exists():
        old = read_json(path)
        validate_record(old, kind, verified, fixture=fixture)
        if path.read_bytes() != (json.dumps(old, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii"):
            raise AcceptanceBlocked("EXISTING_RECORD_ENCODING_INVALID")
        return {"status": "EXISTING_IMMUTABLE_DECISION_PRESERVED", "path": str(path), "sha256": file_sha(path)}
    if pending.exists():
        old = read_json(pending)
        validate_record(old, kind, verified, fixture=fixture)
        pending_payload = (json.dumps(old, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")
        if pending.read_bytes() != pending_payload:
            raise AcceptanceBlocked("PENDING_RECORD_ENCODING_INVALID")
        base.atomic_move_no_replace_write_through(pending, path)
        return {"status": "INTERRUPTED_DECISION_RECOVERED", "path": str(path), "sha256": file_sha(path)}
    base.write_exclusive_durable(pending, payload)
    base.atomic_move_no_replace_write_through(pending, path)
    if file_sha(path) != hashlib.sha256(payload).hexdigest():
        raise AcceptanceBlocked("PUBLISHED_RECORD_HASH_INVALID")
    return {"status": "OWNER_DECISION_RECORDED_FIXTURE_ONLY" if fixture else "OWNER_DECISION_RECORDED", "path": str(path), "sha256": file_sha(path)}


def _prompt(kind: str, expected_identity: str, input_fn: Callable[[str], str]) -> tuple[str, str, str]:
    identity = input_fn(f"Enter adopted System Owner identity exactly ({expected_identity}): ").strip()
    if identity != expected_identity:
        raise AcceptanceBlocked("OWNER_IDENTITY_ATTESTATION_MISMATCH")
    decision_type = "POLICY_ACCEPTANCE" if kind == "policy" else "SOURCE_QUALIFICATION"
    answer = input_fn(f"Type exactly APPROVE {decision_type} or REJECT {decision_type}: ").strip()
    if answer not in (f"APPROVE {decision_type}", f"REJECT {decision_type}"):
        raise AcceptanceBlocked("EXPLICIT_DECISION_REQUIRED")
    rationale = input_fn("Enter this decision's rationale: ").strip()
    if not rationale:
        raise AcceptanceBlocked("OWNER_RATIONALE_REQUIRED")
    return identity, answer.split()[0], rationale


def run_session(*, fixture_root: Path | None = None, input_fn: Callable[[str], str] = input) -> dict:
    verified = verify_evidence(ROOT)
    root, fixture = _decision_root(fixture_root)
    expected_identity = "ISOLATED TEST OWNER" if fixture else verified["adoption"]["owner"]["full_identity"]
    print("D1 package-limit research owner acceptance session; decisions are independent.")
    print(f"Policy: {POLICY_ID} v{POLICY_VERSION}; SHA-256 {verified['manifest']['policy']['sha256']}.")
    print(f"Source: {SOURCE_ID} v{SOURCE_VERSION}; four exact source/test/replay files.")
    print("Evidence: 96 candidates, 480 scenarios; hypothetical fills only; no full-universe or trading authority.")
    decisions = []
    for kind, filename in (("policy", POLICY_FILE), ("source", SOURCE_FILE)):
        destination = root / filename
        if destination.exists():
            old = read_json(destination)
            validate_record(old, kind, verified, fixture=fixture)
            decisions.append({"status": "EXISTING_IMMUTABLE_DECISION_PRESERVED", "path": str(destination), "sha256": file_sha(destination)})
            continue
        pending = destination.with_name(destination.name + ".pending")
        if pending.exists():
            old = read_json(pending)
            validate_record(old, kind, verified, fixture=fixture)
            pending_payload = (json.dumps(old, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")
            if pending.read_bytes() != pending_payload:
                raise AcceptanceBlocked("PENDING_RECORD_ENCODING_INVALID")
            base.atomic_move_no_replace_write_through(pending, destination)
            decisions.append({"status": "INTERRUPTED_DECISION_RECOVERED", "path": str(destination), "sha256": file_sha(destination)})
            continue
        identity, choice, rationale = _prompt(kind, expected_identity, input_fn)
        record = build_record(kind, choice, identity, rationale, verified, fixture=fixture)
        decisions.append(_publish(destination, record, kind, verified, fixture))
    return {"decisions": decisions, "fixture_only": fixture, "workflow_pointer_changed": False,
            "full_universe_materialization_authorized": False, "trading_authorized": False}


def verify_decisions(*, decision_root: Path | None = None, fixture: bool = False) -> dict:
    verified = verify_evidence(ROOT)
    root = Path(decision_root) if decision_root is not None else ROOT / SESSION_PACKAGE / "owner_decisions_v100"
    result = {}
    for kind, filename in (("policy", POLICY_FILE), ("source", SOURCE_FILE)):
        path = root / filename
        record = read_json(path)
        validate_record(record, kind, verified, fixture=fixture)
        payload = (json.dumps(record, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii")
        if path.read_bytes() != payload:
            raise AcceptanceBlocked("DECISION_PHYSICAL_ENCODING_INVALID")
        result[kind] = {"decision": record["decision"], "decision_id": record["decision_id"],
                        "record_sha256": record["record_sha256"], "physical_sha256": file_sha(path)}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("record", "verify"))
    parser.add_argument("--fixture-root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "record":
            if args.fixture_root is None and not sys.stdin.isatty():
                raise AcceptanceBlocked("OWNER_INTERACTIVE_CONSOLE_REQUIRED")
            result = run_session(fixture_root=args.fixture_root)
        else:
            root = args.fixture_root
            if root is not None:
                _decision_root(root)
            result = verify_decisions(decision_root=root, fixture=root is not None)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (AcceptanceBlocked, OSError, ValueError) as exc:
        print("D1_PACKAGE_LIMIT_OWNER_ACCEPTANCE_BLOCKED:" + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
