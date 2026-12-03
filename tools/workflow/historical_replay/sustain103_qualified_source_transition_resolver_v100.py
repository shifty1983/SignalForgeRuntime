"""Isolated source-transition adapter for the sustain103 successor qualifier.

This module preserves the Gate 536 historical pins. It recognizes only the
byte-exact Gate 547 storage amendment and the accepted Gate 536 test-source
successor, the latter strictly as qualification evidence (not runtime code
authority). It does not create permits, leases, or production authority.
"""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import types
import zipfile

from signalforge.runtime.storage_governance_v100 import require, sha
from tools.workflow.governance import signalforge_admin_decision_registry_v100 as registry
from tools.workflow.historical_replay import production_configuration_qualification_v100 as original
from tools.workflow.historical_replay import failed_lease_source_compatibility_v100 as gate547

ROOT = Path(__file__).resolve().parents[3]
GATE536_PACKAGE = ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/package_manifest_v100.json"
GATE536_PACKAGE_SHA256 = "8a190a17f80b83a91e50035b12aef48fbc023fd4c44b74a881a42c24ab04d66a"
GATE536_ZIP = ROOT / "artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1.zip"
GATE536_ZIP_SHA256 = "203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85"
GATE536_QUALIFICATION = ROOT / "artifacts/current_run/gate536_test_source_successor_acceptance_v100/successor_source_qualification_record_v100.json"
GATE536_QUALIFICATION_SHA256 = "45f80fd1377e57110ad1009b7d4d34eea3f0563459fbf5fac4a829bb85cc392b"
GATE536_OWNER_DECISION = ROOT / "artifacts/current_run/gate536_successor_owner_acceptance_v101/owner_source_qualification_decision_v102.json"
GATE536_OWNER_DECISION_SHA256 = "e2dacb24d4485e271d24657d51c07a311f88d6427ef2bc77a9b262f5a2e2e026"
GATE536_EVENT_PATH = ROOT / "workflow/governance/decision_registry_v100/00000018_2ca2d29f5c154544863a9db25b4876b4.json"
GATE536_EVENT_SHA256 = "f18e9be58d24facb239a0bd1f602921d7a6799c5313fb76c49f879e6c3978e8d"
GATE536_REGISTRY_HEAD = "1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd"
GATE536_TEST_REL = Path("tests/test_production_recovery_execution_v100.py")
GATE536_TEST_OLD_SHA256 = "181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595"
GATE536_TEST_NEW_SHA256 = "2d3a94d0951be843b6be6f73e55699e2c3532dd98e44fb332ff2cdc608c9cb54"
GATE547_AMENDMENT = ROOT / "artifacts/current_run/547_failed_lease_disposition_v100/source_amendment.json"
GATE547_AMENDMENT_SHA256 = "e4d0a50aa83be60e2e6d2f0685895e6c5dbf660789b4d2ea343a8e22d8213772"
GATE547_PACKAGE = ROOT / "artifacts/current_run/547_failed_lease_disposition_v100/package_manifest.json"
GATE547_PACKAGE_SHA256 = "11fcba19dc3fac2bf80789f4d307733d0d26b2eeee97aa122d190e1b0d9a2e5a"
GATE547_VERIFICATION = ROOT / "artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1/validation/gate547_verification.json"
GATE547_VERIFICATION_SHA256 = "1125d5a4f160b700badbf005be253a6a31aa46f8daf114ca3ea56432978457cc"
ORIGINAL_FAILED_LEASE = "2b50fecb297b4d40bceb468eda1d5284"
ORIGINAL_FAILED_ATTEMPT = "b6d0a70da88a4888903ee5d6734b9158"
SUCCESSOR_CANDIDATE_ZIP = ROOT / "artifacts/current_run/sustain103_exceptional_successor_production_qualification_v103/sustain103_exceptional_successor_candidate_v103.zip"
SUCCESSOR_CANDIDATE_SHA256 = "4f26c5c932c0a38714c8eac8d021553b6a77971781b89d5950c1b7f4f2d89ff7"
SUCCESSOR_LINEAGE = "sustain103_exceptional_successor_candidate_v103"


class SourceTransitionBlocked(RuntimeError):
    pass


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_gate547_transition() -> dict:
    """Verify the exact accepted one-guard storage amendment, never a broad diff."""
    require(sha(GATE547_AMENDMENT) == GATE547_AMENDMENT_SHA256, "GATE547_AMENDMENT_EVIDENCE_CHANGED")
    require(sha(GATE547_PACKAGE) == GATE547_PACKAGE_SHA256, "GATE547_PACKAGE_CHANGED")
    require(sha(GATE547_VERIFICATION) == GATE547_VERIFICATION_SHA256, "GATE547_VERIFICATION_CHANGED")
    verification = json.loads(GATE547_VERIFICATION.read_text(encoding="utf-8-sig"))
    require(verification.get("result") == "PASS" and
            verification.get("original_sha256") == gate547.OLD_SHA and
            verification.get("amended_sha256") == sha(gate547.CORE) and
            verification.get("verified_scope") ==
            "One transaction-load compatibility guard only; calculations and policy unchanged.",
            "GATE547_ACCEPTED_VERIFICATION_INVALID")
    package = json.loads(GATE547_PACKAGE.read_text(encoding="utf-8-sig"))
    package_digest = package.pop("package_sha256", None)
    require(package_digest == "96b8f480417ccf6bbc24dbc518719f4822af61078120fd92881992057671b145" and
            hashlib.sha256(_canonical(package)).hexdigest() == package_digest,
            "GATE547_PACKAGE_DIGEST_INVALID")
    record = gate547.verify_amendment()
    require(record["original_sha256"] == gate547.OLD_SHA and record["amended_sha256"] == sha(gate547.CORE),
            "GATE547_AMENDMENT_BINDING_CHANGED")
    require(record["scope"] == "One transaction-load compatibility guard only; calculations and policy unchanged.",
            "GATE547_SCOPE_CHANGED")
    return record


def verify_gate536_test_transition() -> dict:
    """Verify registry acceptance of the exact test-only successor source set."""
    require(sha(GATE536_PACKAGE) == GATE536_PACKAGE_SHA256, "GATE536_HISTORICAL_PACKAGE_CHANGED")
    require(sha(GATE536_ZIP) == GATE536_ZIP_SHA256, "GATE536_SUCCESSOR_ZIP_CHANGED")
    require(sha(GATE536_QUALIFICATION) == GATE536_QUALIFICATION_SHA256, "GATE536_QUALIFICATION_RECORD_CHANGED")
    require(sha(GATE536_OWNER_DECISION) == GATE536_OWNER_DECISION_SHA256, "GATE536_OWNER_DECISION_CHANGED")
    require(sha(GATE536_EVENT_PATH) == GATE536_EVENT_SHA256, "GATE536_ACCEPTANCE_EVENT_CHANGED")

    historical = json.loads(GATE536_PACKAGE.read_text(encoding="utf-8-sig"))
    old_pins = historical["accepted_infrastructure_source_pins"]
    test_pin = next((value for name, value in old_pins.items()
                     if Path(name).as_posix() == GATE536_TEST_REL.as_posix()), None)
    require(test_pin == GATE536_TEST_OLD_SHA256,
            "GATE536_ORIGINAL_TEST_PIN_MISMATCH")

    qualification = json.loads(GATE536_QUALIFICATION.read_text(encoding="utf-8-sig"))
    decision = json.loads(GATE536_OWNER_DECISION.read_text(encoding="utf-8-sig"))
    require(decision.get("record_sha256") == registry._record_digest(decision, "record_sha256") and
            decision.get("decision") == "APPROVE" and decision.get("decision_type") == "SOURCE_QUALIFICATION" and
            decision.get("owner", {}).get("full_identity") == "Tony Greener", "GATE536_OWNER_DECISION_INVALID")
    require(decision.get("scope", {}).get("candidate_zip_sha256") == GATE536_ZIP_SHA256 and
            decision.get("scope", {}).get("candidate_zip_path", "").endswith("gate536_test_source_successor_candidate_2d3a94d0_v1.zip"),
            "GATE536_DECISION_SCOPE_MISMATCH")
    require(decision.get("scope", {}).get("production_authority_granted") is False,
            "GATE536_SCOPE_MUST_NOT_GRANT_PRODUCTION_AUTHORITY")
    require(qualification.get("record_payload_sha256") == decision.get("scope", {}).get("qualification_record_payload_sha256") and
            qualification.get("source_transition", {}).get("original_gate536_pin_modified") is False and
            qualification.get("source_transition", {}).get("current_test_sha256") == GATE536_TEST_NEW_SHA256 and
            qualification.get("source_transition", {}).get("gate536_original_accepted_test_sha256") == GATE536_TEST_OLD_SHA256,
            "GATE536_SOURCE_TRANSITION_RECORD_MISMATCH")
    require("no production authority" in qualification.get("scope", "").lower(), "GATE536_TEST_ONLY_SCOPE_REQUIRED")
    inventory = json.loads((ROOT / "artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1/source_inventory.json").read_text(encoding="utf-8"))
    require(_file_digest(ROOT / "artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1/source_inventory.json") ==
            qualification["candidate"]["source_inventory_sha256"], "GATE536_SOURCE_INVENTORY_CHANGED")
    inventory_rows = inventory.get("sources", inventory.get("source_inventory", []))
    require(len(inventory_rows) == 12, "GATE536_SOURCE_INVENTORY_COUNT_MISMATCH")
    candidate_root = ROOT / "artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1"
    for row in inventory_rows:
        physical = ROOT / row["path"]
        snapshot = candidate_root / "snapshot" / row["path"]
        require(physical.is_file() and snapshot.is_file() and physical.stat().st_size == row["bytes"] and
                snapshot.stat().st_size == row["bytes"] and sha(physical) == row["sha256"] == sha(snapshot),
                "GATE536_ACCEPTED_SOURCE_SNAPSHOT_MISMATCH:" + row["path"])
    test_row = next((row for row in inventory_rows if row.get("path") == GATE536_TEST_REL.as_posix()), None)
    current_test = ROOT / GATE536_TEST_REL
    require(test_row and test_row.get("sha256") == GATE536_TEST_NEW_SHA256 and sha(current_test) == GATE536_TEST_NEW_SHA256,
            "GATE536_CURRENT_TEST_BYTES_MISMATCH")

    with zipfile.ZipFile(GATE536_ZIP) as archive:
        require(archive.testzip() is None, "GATE536_SUCCESSOR_ZIP_CORRUPT")
        payload_names = archive.namelist()
        require(any(name.endswith("tests/test_production_recovery_execution_v100.py") and
                    hashlib.sha256(archive.read(name)).hexdigest() == GATE536_TEST_NEW_SHA256
                    for name in payload_names), "GATE536_TEST_NOT_IN_ACCEPTED_PACKAGE")

    authority = registry.load_adopted_authority(ROOT)
    chain = registry.verify_registry(ROOT / "workflow/governance/decision_registry_v100", authority, repo=ROOT)
    require(chain["event_count"] == 18 and chain["head_sha256"] == GATE536_REGISTRY_HEAD and
            chain["pending_write_count"] == 0, "GATE536_REGISTRY_STATE_CHANGED")
    advances = [event for event in chain["events"] if event.get("decision_id") == decision["decision_id"] and
                event.get("event_type") == "ADVANCE"]
    require(len(advances) == 1 and advances[0].get("candidate_zip_sha256") == GATE536_ZIP_SHA256 and
            advances[0].get("authorization", {}).get("record_sha256") == decision["record_sha256"],
            "GATE536_REGISTRY_ACCEPTANCE_NOT_BOUND")
    return {
        "decision_id": decision["decision_id"], "decision_record_sha256": decision["record_sha256"],
        "decision_file_sha256": GATE536_OWNER_DECISION_SHA256, "candidate_zip_sha256": GATE536_ZIP_SHA256,
        "test_source_sha256": GATE536_TEST_NEW_SHA256, "historical_pin_sha256": GATE536_TEST_OLD_SHA256,
        "registry_sequence": chain["event_count"], "registry_head_sha256": chain["head_sha256"],
        "scope": "accepted qualification-test dependency only; no production authority",
    }


def effective_source_map() -> dict:
    """Return a separate overlay; the Gate 536 package and its pins are untouched."""
    verify_gate547_transition()
    test_transition = verify_gate536_test_transition()
    package = json.loads(GATE536_PACKAGE.read_text(encoding="utf-8-sig"))
    historical = dict(package["accepted_infrastructure_source_pins"])
    entries = []
    for name, old_sha in historical.items():
        path = (ROOT / name).resolve()
        observed = sha(path)
        if observed == old_sha:
            effective = old_sha
            authority = "ORIGINAL_GATE536_PIN"
        elif path == gate547.CORE and old_sha == gate547.OLD_SHA:
            require(observed == verify_gate547_transition()["amended_sha256"], "GATE547_SUCCESSOR_SOURCE_MISMATCH")
            effective = observed
            authority = "GATE547_EXACT_STORAGE_AMENDMENT"
        elif path == (ROOT / GATE536_TEST_REL).resolve() and old_sha == GATE536_TEST_OLD_SHA256:
            require(observed == GATE536_TEST_NEW_SHA256, "GATE536_SUCCESSOR_TEST_SOURCE_MISMATCH")
            effective = observed
            authority = "GATE536_QUALIFICATION_TEST_DEPENDENCY_ONLY"
        else:
            raise SourceTransitionBlocked("UNAUTHORIZED_SOURCE_TRANSITION:" + name)
        entries.append({"path": name, "historical_sha256": old_sha, "effective_sha256": effective,
                        "authority": authority})
    body = {
        "format": "SUSTAIN103_QUALIFICATION_SOURCE_MAP_V100",
        "historical_package_manifest_sha256": GATE536_PACKAGE_SHA256,
        "historical_source_pins": historical,
        "effective_entries": entries,
        "gate547_amendment_sha256": GATE547_AMENDMENT_SHA256,
        "gate536_owner_decision_file_sha256": GATE536_OWNER_DECISION_SHA256,
        "gate536_registry_event_sha256": GATE536_EVENT_SHA256,
        "gate536_successor_zip_sha256": GATE536_ZIP_SHA256,
        "gate536_test_transition": test_transition,
        "production_authority_granted": False,
    }
    body["effective_map_sha256"] = hashlib.sha256(_canonical(body)).hexdigest()
    return body


def _transition_match(path: Path, expected: str, source_map: dict) -> bool:
    path = Path(path).absolute()
    try:
        observed = sha(path)
    except OSError:
        return False
    if observed == expected:
        return True
    entry = next((item for item in source_map["effective_entries"] if
                  (ROOT / item["path"]).resolve() == path and item["historical_sha256"] == expected), None)
    return bool(entry and observed == entry["effective_sha256"] and entry["authority"] in {
        "GATE547_EXACT_STORAGE_AMENDMENT", "GATE536_QUALIFICATION_TEST_DEPENDENCY_ONLY"})


def _adapted_qualification(source_map: dict):
    """AST-adapt exactly the accepted resolver's one source-pin comparison."""
    function = gate547.infrastructure_checks(original._qualification, 1)
    namespace = dict(function.__globals__)
    namespace["source_matches"] = lambda path, expected: _transition_match(path, expected, source_map)
    return types.FunctionType(function.__code__, namespace, function.__name__, function.__defaults__, function.__closure__)


def qualify_successor_date(date: str, *, successor_lineage: str, lease_id: str, permit: dict,
                           isolation_scope: str, source_map: dict | None = None) -> dict:
    """Run the real production qualifier only under explicit successor bindings.

    This is qualification evidence only. It cannot allocate or mutate a lease.
    The original failed lease is always rejected; callers need a separately
    governed future successor permit binding this exact effective map.
    """
    require(isolation_scope == "ISOLATED_QUALIFICATION_ONLY", "LIVE_SOURCE_AUTHORITY_NOT_GRANTED")
    mapping = effective_source_map()
    require(source_map is None or source_map == mapping, "EFFECTIVE_SOURCE_MAP_CHANGED")
    require(successor_lineage == SUCCESSOR_LINEAGE, "WRONG_SUCCESSOR_LINEAGE")
    require(lease_id and lease_id != ORIGINAL_FAILED_LEASE, "ORIGINAL_FAILED_LEASE_FORBIDDEN")
    require(date == "2023-06-27", "DATE_OUTSIDE_EXCEPTIONAL_QUALIFICATION_SCOPE")
    require(sha(SUCCESSOR_CANDIDATE_ZIP) == SUCCESSOR_CANDIDATE_SHA256, "SUCCESSOR_CANDIDATE_CHANGED")
    require(permit.get("lineage_kind") == "JUNE27_EXCEPTIONAL_SUCCESSOR" and
            permit.get("exception_attempt_id") == ORIGINAL_FAILED_ATTEMPT and
            permit.get("source_transition_map_sha256") == mapping["effective_map_sha256"] and
            permit.get("successor_candidate_zip_sha256") == SUCCESSOR_CANDIDATE_SHA256,
            "SUCCESSOR_PERMIT_SOURCE_MAP_BINDING_REQUIRED")
    resolver = _adapted_qualification(mapping)
    # The resolver is the actual accepted _qualification body. Only the exact
    # source equality expression is adapted; date/oracle/configuration checks
    # remain untouched and may still reject the date.
    return resolver(date)
