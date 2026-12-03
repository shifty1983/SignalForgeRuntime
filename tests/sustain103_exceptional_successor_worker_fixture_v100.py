"""Test-only lifecycle substitution for the real v103 worker CLI rehearsal."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import zstandard
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from signalforge.runtime.storage_governance_v100 import GIB, RetentionClass as RC, digest, sha, require, process_identity, canonical
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance as NativeGovernance, MODE, EXTENT
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as base
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import QUALIFICATION_SHA, FULL_CHAIN
from tools.workflow.historical_replay.production_date_owned_scratch_release_v100 import DateOwnedScratchRecoveryLifecycle

PRODUCER = {"path": "isolated-fixture-producer", "version": "v100", "sha256": "1" * 64,
            "configuration_sha256": "2" * 64}
CHECKS = ("stage12_exact_parity", "stage13_exact_parity", "candidate_identity",
          "qualified_determinism", "reader_compatibility", "full_chain_retained")


def fixture_selection(date, _permit):
    return {"decision_date": date, "binding": {"producer_configuration_group": "fixture-successor"},
            "historical_manifest_record": {"expected_stage13_row_count": 1}}


class FixtureLifecycle(DateOwnedScratchRecoveryLifecycle):
    """Only reconstruction and historical-oracle validation are fixture seams.

    The inherited storage archive, receipt publication, checkpoint, accounting,
    and scratch-release methods remain the original implementations.
    """
    def verify_inventory_reference(self, reference):
        require(isinstance(reference, dict) and set(reference) >= {"path", "sha256"},
                "FIXTURE_BATCH_INVENTORY_REQUIRED")
        path = Path(reference["path"]).resolve()
        require(path.is_relative_to(ROOT / ".isolated") and sha(path) == reference["sha256"],
                "FIXTURE_BATCH_INVENTORY_CHANGED")
        value = json.loads(path.read_text(encoding="utf-8"))
        require(value.get("execution_mode") == MODE and value.get("protected_hashes"),
                "FIXTURE_BATCH_INVENTORY_INVALID")
        return value

    def reconstruct_once(self):
        l = self.g.snapshot()["leases"][self.lease]
        date = l["active_date"]
        require(self.fixture and date in self.g.snapshot()["leases"][self.lease]["permit"]["dates"],
                "FIXTURE_RECONSTRUCTION_SCOPE_INVALID")
        require(any(w["pid"] == os.getpid() and w["start"] == __import__(
            "signalforge.runtime.storage_governance_v100", fromlist=["process_identity"]
        ).process_identity()["start"] for w in l["workers"]), "FIXTURE_WORKER_NOT_REGISTERED")
        self.verify_inventory_reference(self.batch_inventory)
        attempt = l["dates"][date]["attempt_id"]
        folder = self.root / ".work" / date / attempt
        self.g.governed_mkdir(self.lease, folder)
        for logical in sorted(FULL_CHAIN):
            path = folder / logical
            aid = self.declare(path, cap=1024 * 1024, phase_role="RAW_REPLAY")
            if logical == "construction.jsonl":
                row = {"candidate_key": "fixture-candidate"}
            elif logical == "pareto_dispositions.jsonl":
                row = {"candidate_key": "fixture-candidate", "horizon_days": 5,
                       "pareto_disposition": "RETAINED"}
            else:
                row = {"date": date, "logical": logical, "fixture_only": True}
            content = (json.dumps(row, sort_keys=True) + "\n").encode("utf-8")
            with self.g.governed_open(self.lease, aid, "xb") as writer:
                writer.write(content)
            self.g.seal_artifact(self.lease, aid)
        marker = folder / "worker_result_production_v100.json"
        marker_aid = self.declare(marker, cap=1024 * 1024, phase_role="EVIDENCE")
        registered = next(w for w in l["workers"] if w["pid"] == os.getpid())
        record = {"decision_date": date, "execution_mode": MODE,
                  "core_sha256": base.CORE_SHA, "manifest_sha256": base.MANIFEST_SHA,
                  "second_replay_executed": False, "batch_inventory": self.batch_inventory,
                  "result": {"fixture_only": True, "decision_date": date},
                  "worker_process_identity": process_identity(),
                  "registered_worker_identity": registered,
                  "worker_parent_process_identity": process_identity(os.getppid()),
                  "controller_process_identity": l["owner"], "python_executable": sys.executable,
                  "zstandard_version": zstandard.__version__,
                  "zstandard_module": str(Path(zstandard.__file__).resolve())}
        with self.g.governed_open(self.lease, marker_aid, "xb", encoding="utf-8") as writer:
            writer.write(json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        self.g.seal_artifact(self.lease, marker_aid)
        return record["result"], folder

    def validate_receipt(self, bundle, date):
        receipt = self.store.verify_bundle(bundle, self.manifest, date)
        require(receipt.get("fixture_only") is True and receipt.get("decision_date") == date and
                receipt.get("execution_mode") == MODE and receipt.get("second_replay_executed") is False,
                "FIXTURE_RECEIPT_CONTRACT_INVALID")
        require(set(receipt.get("artifacts", {})) == FULL_CHAIN | {"worker/worker_result_production_v100.json"},
                "FIXTURE_RECEIPT_ARTIFACT_SET_INVALID")
        metadata = receipt.get("storage_artifacts", {})
        require(set(metadata) == set(receipt["artifacts"]), "FIXTURE_RECEIPT_METADATA_SET_INVALID")
        registry = self.g.snapshot()["leases"][self.lease]["artifacts"]
        for name, record in receipt["artifacts"].items():
            value = metadata[name]
            require(value["storage_class"] == RC.REQUIRED_ACCEPTED_EVIDENCE and
                    value["stored_sha256"] == record["stored_sha256"] and
                    value["raw_sha256"] == record["raw_sha256"] and
                    value["producer"] == self.producer and
                    value["retention_owner"] == self.g.snapshot()["leases"][self.lease]["run_id"],
                    "FIXTURE_RECEIPT_ARCHIVE_BINDING_INVALID")
        return receipt

    def accept_production_date(self, result, attempt, *, reader_validator, inject=lambda _stage: None):
        """Fixture result adapter; delegates archive/publication/checkpoint/accounting to accepted code."""
        l = self.g.snapshot()["leases"][self.lease]
        date = l["active_date"]
        require(result == {"fixture_only": True, "decision_date": date}, "FIXTURE_RESULT_DATE_MISMATCH")
        folder = Path(attempt)
        staging = self.root / ".work" / date / ("publish_" + l["dates"][date]["attempt_id"])
        artifacts, keepers, scratch = {}, {}, []
        for path in sorted(p for p in folder.iterdir() if p.is_file()):
            logical = ("worker/" + path.name) if path.name == "worker_result_production_v100.json" else path.name
            scratch_id = self.g.find_artifact(self.lease, path)
            archive, keeper = self.archive(path, staging / (logical.replace("/", "__") + ".zst"), 1024 * 1024)
            self.g.bind_keeper(self.lease, scratch_id, keeper)
            artifacts[logical], keepers[logical] = archive, keeper
            scratch.append(scratch_id)
        require(reader_validator(staging, artifacts, self.selection, self) is True,
                "FIXTURE_READER_VALIDATION_FAILED")
        current = self.g.snapshot()["leases"][self.lease]["artifacts"]
        scratch = list(dict.fromkeys(scratch + [aid for aid, artifact in current.items()
            if artifact["date"] == date and not artifact["deleted"] and
            artifact["storage_class"] == RC.TEMPORARY_EXECUTION_ARTIFACT]))
        registry = self.g.snapshot()["leases"][self.lease]["artifacts"]
        receipt = {"receipt_version": "isolated_successor_fixture_v100", "fixture_only": True,
                   "execution_mode": MODE, "second_replay_executed": False,
                   "decision_date": date, "manifest_sha256": self.manifest,
                   "storage_policy_sha256": self.g.policy.sha256,
                   "core_sha256": base.CORE_SHA, "producer_configuration_group": "fixture-successor",
                   "batch_inventory": self.batch_inventory,
                   "required_checks": {key: True for key in CHECKS}, "artifacts": artifacts,
                   "storage_artifacts": {name: {k: registry[aid][k] for k in (
                       "storage_class", "producer", "retention_owner", "run_id", "manifest_sha256",
                       "policy_sha256", "stored_sha256", "raw_sha256", "logical_bytes", "allocated_bytes")}
                       for name, aid in keepers.items()}}
        self.g.governed_mkdir(self.lease, staging)
        require(staging.is_dir(), "FIXTURE_STAGING_DIRECTORY_NOT_CREATED")
        self.atomic_json(staging / "acceptance_receipt.json", receipt)
        accepted = self.root / "accepted" / date / l["dates"][date]["attempt_id"]
        self.publish(staging, accepted, date)
        receipt_sha = sha(accepted / "acceptance_receipt.json")
        for aid in scratch:
            artifact = self.g.artifact(self.lease, aid)
            self.g.record_dependency_release(self.lease, aid, "archive_and_reader_validation",
                owner=l["run_id"], evidence_sha256=receipt_sha,
                consumed_raw_sha256=artifact["raw_sha256"])
        self.cleanup(scratch)
        self.g.finish_date(self.lease, date)
        return {"fixture_publication": True, "receipt_sha256": receipt_sha}


def install_worker_fixture(wrapper_path: Path, *, out: Path):
    """Patch only fixture boundaries, then call the actual v103 worker CLI."""
    batch.ROOT = ROOT
    batch.OUT = Path(out).resolve()
    batch.__file__ = str(Path(wrapper_path).resolve())
    def fixture_lifecycle(*args, **kwargs):
        kwargs["fixture_mode"] = True
        return FixtureLifecycle(*args, **kwargs)
    batch.DateOwnedScratchRecoveryLifecycle = fixture_lifecycle
    batch.qualification = lambda _date: None
    batch.validated.producer = lambda _permit: dict(PRODUCER)
    batch.base.GovernedRecoveryLifecycle.frozen_selection = staticmethod(fixture_selection)
    original = NativeGovernance
    def governance(path, **_kwargs):
        g = original(path, fixture_mode=True, free_provider=lambda: 200 * GIB)
        native_reserve = g.reserve_date
        exceptional_id = os.environ.get("SF_EXCEPTIONAL_ATTEMPT_ID")
        parent_attempt = os.environ.get("SF_EXCEPTIONAL_PARENT_ATTEMPT")
        def reserve(lease, date, *, retry=False):
            attempt_id = native_reserve(lease, date, retry=retry)
            if date == "2023-06-27" and exceptional_id:
                with g.transaction() as state:
                    row = state["leases"][lease]["dates"][date]
                    row["attempt_id"] = exceptional_id
                    row["exceptional_lineage"] = {"sequence": 1, "parent_attempt_id": parent_attempt,
                        "kind": "OWNER_AUTHORIZED_EXCEPTION_FIXTURE_ONLY"}
                return exceptional_id
            return attempt_id
        g.reserve_date = reserve
        return g
    batch.ProductionVolumeGovernance = governance
    state_root = Path(os.environ["SF_FIXTURE_STATE"]).resolve()
    batch.state_governance = lambda: governance(state_root)
    original_fresh_worker = batch.fresh_worker
    def observed_fresh_worker(g, lease, date, manifest):
        identity = process_identity()
        owner = g.snapshot()["leases"][lease]["owner"]
        require(identity == owner, "FIXTURE_CONTROLLER_LAUNCHER_IDENTITY_CHANGED")
        diagnostic = {"date": date, "launcher_process_identity": identity,
                      "lease_controller_identity": owner,
                      "interpreter": sys.executable,
                      "worker_command_target": str(Path(wrapper_path).resolve())}
        out_dir = Path(os.environ["SF_FIXTURE_IDENTITY_DIR"])
        target = out_dir / (date + ".json")
        if target.exists():
            require(target.read_bytes() == canonical(diagnostic) + b"\n", "FIXTURE_LAUNCH_IDENTITY_CONFLICT")
        else:
            with target.open("xb") as stream:
                stream.write(canonical(diagnostic) + b"\n"); stream.flush(); os.fsync(stream.fileno())
        return original_fresh_worker(g, lease, date, manifest)
    batch.fresh_worker = observed_fresh_worker
    original_save = batch.save_manifest
    batch.save_manifest = lambda path, value, **_kwargs: original_save(
        path, value, free_provider=lambda: 200 * GIB)
    batch.terminal = lambda _manifest, failure=None: 1 if failure else 0
    return batch
