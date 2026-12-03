from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import uuid

from tools.workflow.governance import signalforge_admin_registry_successor_v107 as registry
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "workflow/governance/decision_registry_v100"
ENTRY = ROOT / "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v112.py"
PREFIX_REFERENCE = ROOT / "artifacts/srjpf/j27_v111_pf_20261030/accepted_prefix_reference_v110.json"
ACCEPTED_PREFLIGHT = ROOT / "artifacts/current_run/537_capacity_capped_production_recovery_batch_v101/batches/sustain103-june27-canary/batch_manifest.json"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def copy_registry(destination: Path) -> dict[str, str]:
    destination.mkdir(parents=True)
    source_root = Path(os.environ.get("SF_V112_SEQUENCE78_REGISTRY", CANONICAL)).resolve()
    source_state = registry.verify_registry(source_root, repo=ROOT, source_root=ROOT)
    copied = {}
    for _sequence, _event_id, source in registry.v102._event_files(source_root):
        target = destination / source.name
        shutil.copyfile(source, target)
        copied[source.name] = sha(target)
    result = registry.verify_registry(destination, repo=ROOT, source_root=ROOT)
    if (result["event_count"] != source_state["event_count"] or
            result["head_sha256"] != source_state["head_sha256"] or
            result["pending_write_count"] != 0):
        raise AssertionError("sequence-72 snapshot identity mismatch")
    return copied


class V112RegistryConsumerTests(unittest.TestCase):
    def setUp(self):
        self.root = ROOT / "artifacts/srjpf" / ("v112_" + uuid.uuid4().hex[:8])
        self.root.mkdir()
        self.registry = self.root / "registry"
        self.event_hashes = copy_registry(self.registry)
        self.batch_dir = self.root / "batches" / "sustain103-june27-canary"
        self.batch_dir.mkdir(parents=True)
        self.preflight = self.batch_dir / "batch_manifest.json"

    def tearDown(self):
        shutil.rmtree(self.root)

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", str(ENTRY), *args], cwd=ROOT,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)

    def test_actual_preflight_prepare_and_fail_closed_controller_boundary(self):
        if not PREFIX_REFERENCE.is_file():
            self.skipTest("previously verified immutable 443-date reference file is not locally readable")
        script = f'''import json, shutil, sys
from pathlib import Path
sys.path[:0] = [r"{ROOT}", r"{ROOT / 'src'}"]
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v112 as app
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as v111
from signalforge.runtime.storage_governance_v100 import StoragePolicy, GIB
root = Path(r"{self.root}")
registry_root = root / "registry"
source_preflight = root / "batches" / "sustain103-june27-canary" / "batch_manifest.json"
output = root / "batches" / "sustain103-june27-canary" / "preflight.json"
class FakeGovernance:
    policy = StoragePolicy()
    def snapshot(self): return {{"leases": {{}}}}
    def _free(self): return 200 * GIB
    def _required(self, state, *, extra=0): return (self.policy.hard_floor + self.policy.reserve + self.policy.margin + self.policy.control_allowance + extra)
batch.DispositionVolumeGovernance = lambda _state: FakeGovernance()
source_manifest = json.loads(Path(r"{ACCEPTED_PREFLIGHT}").read_text(encoding="utf-8-sig"))["manifest"]
if source_manifest["selected_dates"] != ["2023-06-27"] or source_manifest["accepted_date_count"] != 469: raise SystemExit("accepted preflight evidence mismatch")
accepted_dates = list(source_manifest["accepted_evidence"])
batch.verified_accepted_dates = lambda rows, _g: {{date: {{"kind":"PREVIOUSLY_VERIFIED_PREFIX_FIXTURE"}} for date in accepted_dates}}
def reuse_prefix(*, destination, **kwargs):
    target = Path(destination); target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(r"{PREFIX_REFERENCE}"), target)
    envelope = json.loads(target.read_text(encoding="utf-8"))
    return {{**envelope, "reused": True}}
v111.create_production_prefix_reference = reuse_prefix
args = ["--repo", r"{ROOT}", "--registry", str(registry_root), "--state", str(root/"fixture_state"), "--batch-id", "sustain103-june27-canary", "--max-dates", "1"]
code = app.main(["preflight", *args, "--output", str(output)])
if code: raise SystemExit(code)
code = app.main(["prepare", *args, "--batch", str(output)])
if code: raise SystemExit(code)
prepared = json.loads(output.with_name("batch_manifest_june27_successor_v110.json").read_text(encoding="utf-8"))["manifest"]
if prepared["plan"]["dates"] != ["2023-06-27"] or prepared["plan"]["limit"] != 1: raise SystemExit("date scope mismatch")
if prepared["plan"]["permit"]["controller_sha256"] != hashlib.sha256(Path(app.__file__).read_bytes()).hexdigest(): raise SystemExit("wrapper identity mismatch")
code = app.main(["execute", *args, "--batch", str(output.with_name("batch_manifest_june27_successor_v110.json")), "--plan-sha256", prepared["plan_sha256"], "--authorization", str(root/"missing_live_auth.json"), "--prefix-reference", str(output.parent/"accepted_prefix_reference_v110.json")])
if code != 2: raise SystemExit("missing-live-authorization did not fail closed")
manifest_path = output.with_name("batch_manifest_june27_successor_v110.json")
authorization = Path(prepared["plan"]["permit"]["governance_context"]["authorization_path"])
prefix_path = output.parent/"accepted_prefix_reference_v110.json"
common = ["--repo", r"{ROOT}", "--registry", str(registry_root), "--batch", str(manifest_path),
    "--plan-sha256", prepared["plan_sha256"], "--authorization", str(authorization),
    "--prefix-reference", str(prefix_path), "--validate-only"]
if app.main(["controller", *common]) != 2: raise SystemExit("controller boundary did not fail closed")
envelope = json.loads(manifest_path.read_text(encoding="utf-8")); manifest = envelope["manifest"]
manifest["phase"] = "RUNNING"; manifest["lease"] = "fixture-no-lease"; manifest["active_date"] = "2023-06-27"
envelope["sha256"] = v111.digest(manifest); manifest_path.write_bytes(v111.canonical(envelope)+b"\\n")
if app.main(["worker", *common]) != 2: raise SystemExit("worker boundary did not fail closed")
'''
        script = "import hashlib\n" + script
        completed = subprocess.run([sys.executable, "-B", "-c", script], cwd=ROOT,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertIn('"selected_dates": ["2023-06-27"]', completed.stdout)
        self.assertIn('"hard_stop_before": "2023-06-28"', completed.stdout)
        self.assertIn('EXPLICIT_LIVE_CONTINUATION_FLAG_REQUIRED', completed.stdout)
        preserve_to = os.environ.get("SF_V112_PRESERVE_PREPARED")
        if preserve_to:
            destination = Path(preserve_to).resolve()
            destination.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.batch_dir / "batch_manifest_june27_successor_v110.json",
                            destination / "prepared_manifest.json")
            shutil.copyfile(self.batch_dir / "accepted_prefix_reference_v110.json",
                            destination / "accepted_prefix_reference.json")
        after = registry.verify_registry(self.registry, repo=ROOT, source_root=ROOT)
        source_root = Path(os.environ.get("SF_V112_SEQUENCE78_REGISTRY", CANONICAL)).resolve()
        source_state = registry.verify_registry(source_root, repo=ROOT, source_root=ROOT)
        self.assertEqual(after["event_count"], source_state["event_count"])
        self.assertEqual(after["head_sha256"], source_state["head_sha256"])
        self.assertEqual({p.name: sha(p) for p in self.registry.glob("*.json")}, self.event_hashes)

    def test_registry_v111_resolver_accepts_sequence_72_without_source_free_bypass(self):
        mapping = resolver.effective_source_map(registry_root=self.registry, repo=ROOT, source_root=ROOT)
        self.assertEqual(mapping["effective_map_sha256"], resolver.BASE_EFFECTIVE_SOURCE_MAP_SHA256)
        expected_release = "sustain103-june27-successor-runtime-v112" if os.environ.get(
            "SF_V112_SEQUENCE78_REGISTRY") else "sustain103-june27-successor-runtime-v111"
        self.assertEqual(mapping["successor_release_id"], expected_release)
        self.assertFalse(mapping["production_authority_granted"])
        self.assertEqual(registry.verify_registry(self.registry, repo=ROOT, source_root=ROOT)["event_count"],
            registry.verify_registry(Path(os.environ.get("SF_V112_SEQUENCE78_REGISTRY", CANONICAL)),
                                     repo=ROOT, source_root=ROOT)["event_count"])

    def test_malformed_or_stale_registry_snapshot_fails_closed(self):
        event = next(self.registry.glob("*.json"))
        original = event.read_bytes()
        event.write_bytes(original + b" ")
        with self.assertRaises(Exception):
            resolver.verify_registry(self.registry, repo=ROOT, source_root=ROOT)


if __name__ == "__main__":
    unittest.main()
