from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import unittest
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TEST_ROOT = ROOT / "artifacts/current_run/.isolated/sustain103-postv109-20261029/t"
REGISTRY_SOURCE = ROOT / "workflow/governance/decision_registry_v100"
V109_DIR = ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v109_candidate"
PREFIX_PROOF = ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/accepted_prefix_physical_proof_v100.json"


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value) -> None:
    path.write_bytes(canonical(value) + b"\n")


class V110ReleaseAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        candidate_dir = Path(os.environ["SUSTAIN103_V110_CANDIDATE_DIR"]).resolve()
        cls.candidate_dir = candidate_dir
        cls.zip_path = candidate_dir / "sustain103_june27_successor_runtime_release_v110.zip"
        cls.release_path = candidate_dir / "release_manifest_v110.json"
        cls.package_path = candidate_dir / "package_manifest.json"
        cls.inventory_path = candidate_dir / "source_inventory_v110.json"
        cls.report_path = candidate_dir / "validation_report.json"
        cls.guide_path = ROOT / "docs/recovery/sustain103_june27_successor_runtime_release_v110.md"
        assert all(path.is_file() for path in (cls.zip_path, cls.release_path, cls.package_path,
                                                cls.inventory_path, cls.report_path, cls.guide_path))
        assert TEST_ROOT.is_dir()

    def _copy_prefix(self, root: Path) -> dict[str, bytes]:
        root.mkdir(parents=True)
        rows = sorted(REGISTRY_SOURCE.glob("[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_*.json"))
        self.assertEqual(len(rows), 60)
        raw = {}
        for path in rows:
            raw[path.name] = path.read_bytes()
            shutil.copyfile(path, root / path.name)
        return raw

    def _extract_snapshot(self, root: Path) -> Path:
        with zipfile.ZipFile(self.zip_path) as archive:
            self.assertIsNone(archive.testzip())
            for member in archive.namelist():
                if not member.startswith("snapshot/"):
                    continue
                relative = member[len("snapshot/"):]
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(member))
        inventory = json.loads(self.inventory_path.read_text(encoding="utf-8"))
        for row in inventory["sources"]:
            self.assertEqual(sha(root / row["path"]), row["sha256"], row["path"])
        return root

    def _evidence(self) -> dict[str, dict[str, str]]:
        paths = {
            "release_zip": self.zip_path,
            "release_manifest": self.release_path,
            "package_manifest": self.package_path,
            "source_inventory": self.inventory_path,
            "validation_report": self.report_path,
            "accepted_prefix_proof": PREFIX_PROOF,
            "predecessor_release_zip": V109_DIR / "sustain103_june27_successor_runtime_release_v109.zip",
            "release_guide": self.guide_path,
        }
        return {key: {"path": path.resolve().relative_to(ROOT).as_posix(), "sha256": sha(path)}
                for key, path in paths.items()}

    def _decision(self, *, sequence: int, head: str, evidence: dict[str, dict[str, str]]) -> dict:
        from tools.workflow.governance import signalforge_admin_registry_successor_v106 as registry
        now = datetime.now(timezone.utc)
        return {
            "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
            "decision_id": "SG-OWNER-SOURCEQUAL-SUSTAIN103-JUNE27-RELEASE-" +
                now.strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:12].upper(),
            "decision_type": "SOURCE_QUALIFICATION", "decision": "APPROVE",
            "decided_at_utc": now.isoformat().replace("+00:00", "Z"),
            "owner": {"full_identity": registry.OWNER,
                "stable_owner_identifier": registry.OWNER,
                "role": "SignalForge Single-Owner Governance Charter " + registry.CHARTER,
                "authority": "Fixture-only source-qualification rehearsal; not an owner decision"},
            "scope": {
                "operation": "QUALIFY_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE",
                "scope_class": "ADMINISTRATIVE_ONLY", "gate_id": registry.GATE,
                "parent_gate_id": registry.PARENT_GATE, "next_admin_gate": registry.NEXT_GATE,
                "registry_sequence": sequence, "registry_head_sha256": head,
                "release_number": 110, "release_id": "sustain103-june27-successor-runtime-v110",
                "batch_id": registry.BATCH_ID, "dates": [registry.DATE], "max_dates": 1,
                "exception_attempt_id": registry.EXCEPTION_ATTEMPT_ID,
                "original_failed_attempt_id": registry.ORIGINAL_ATTEMPT_ID,
                "effective_historical_source_map_sha256": registry.SOURCE_MAP_SHA256,
                "accepted_prefix_proof_sha256": registry.PREFIX_PROOF_SHA256,
                "production_authority_granted": False, "live_production_authorized": False,
                "permit_issuance_authorized": False, "lease_activation_authorized": False,
                "reconstruction_authorized": False, "fixture_only": True,
                "evidence_sha256": evidence,
                "release_package_sha256": evidence["release_zip"]["sha256"],
                "release_manifest_sha256": evidence["release_manifest"]["sha256"],
                "package_manifest_sha256": evidence["package_manifest"]["sha256"],
                "source_inventory_sha256": evidence["source_inventory"]["sha256"],
                "validation_report_sha256": evidence["validation_report"]["sha256"],
            },
            "record_sha256": None,
        }

    def test_existing_v106_cli_contract_accepts_v110_after_exact_event60_prefix(self):
        from tools.workflow.governance import signalforge_admin_registry_successor_v106 as registry
        from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v110 as resolver
        base = TEST_ROOT / ("r" + uuid.uuid4().hex[:7])
        root = base / "registry"
        source_root = self._extract_snapshot(base / "source")
        original = self._copy_prefix(root)
        before = registry.verify_registry(root, repo=ROOT, source_root=source_root)
        self.assertEqual(before["event_count"], 60)
        self.assertEqual(before["head_sha256"], "b43befe584b6a8247eaa15065b1fbd6be7da4e998d26c059615fd471566ef4c3")
        decision = self._decision(sequence=60, head=before["head_sha256"], evidence=self._evidence())
        decision_path = base / "owner_decision_fixture.json"
        decision["record_sha256"] = digest(decision)
        write(decision_path, decision)

        result = registry.qualify_successor_release(root, decision_path, repo=ROOT, source_root=source_root)
        self.assertEqual(result["status"], "APPENDED")
        self.assertEqual(result["event_count"], 66)
        self.assertEqual(result["pending_write_count"], 0)
        for name, raw in original.items():
            self.assertEqual((root / name).read_bytes(), raw)
        verified = registry.verify_registry(root, repo=ROOT, source_root=source_root)
        self.assertEqual(verified["event_count"], 66)
        self.assertEqual(verified["active_gate"], registry.PARENT_GATE)
        self.assertEqual(verified["pending_write_count"], 0)
        effective = resolver.effective_source_map(registry_root=root, repo=ROOT, source_root=source_root)
        self.assertEqual(effective["successor_release_id"], "sustain103-june27-successor-runtime-v110")
        self.assertEqual(effective["effective_map_sha256"], registry.SOURCE_MAP_SHA256)

        replay = registry.qualify_successor_release(root, decision_path, repo=ROOT, source_root=source_root)
        self.assertEqual(replay["status"], "ALREADY_APPENDED")
        self.assertEqual(replay["event_count"], 66)

    def test_stale_sequence60_head_is_rejected_without_append(self):
        from tools.workflow.governance import signalforge_admin_registry_successor_v106 as registry
        base = TEST_ROOT / ("s" + uuid.uuid4().hex[:7])
        root = base / "registry"
        source_root = self._extract_snapshot(base / "source")
        self._copy_prefix(root)
        before = registry.verify_registry(root, repo=ROOT, source_root=source_root)
        # The decision carries a stale predecessor head. The immutable scope
        # validator rejects it before any release events can be appended.
        decision = self._decision(sequence=60, head="0" * 64, evidence=self._evidence())
        decision["record_sha256"] = digest(decision)
        decision_path = base / "owner_decision_fixture.json"
        write(decision_path, decision)
        with self.assertRaisesRegex(registry.RegistryV106Blocked, "OWNER_DECISION_SCOPE_INVALID"):
            registry.qualify_successor_release(root, decision_path, repo=ROOT, source_root=source_root)
        after = registry.verify_registry(root, repo=ROOT, source_root=source_root)
        self.assertEqual(after["event_count"], 60)
        self.assertEqual(after["head_sha256"], before["head_sha256"])


if __name__ == "__main__":
    unittest.main()
