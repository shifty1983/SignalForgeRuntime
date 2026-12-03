from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
import uuid

from tools.workflow.owner_authorization import owner_authorize_v100 as owner_cli


REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv/Scripts/python.exe"
PWSH = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
CANONICAL_REGISTRY = REPO / "workflow/governance/decision_registry_v100"
PREP = REPO / "artifacts/current_run/sustain103_v112_june27_preparation"
BATCH = PREP / "batches/sustain103-june27-canary"
FIXTURES = REPO / "artifacts/current_run/.isolated/owner_authorize_v100"


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + "\n", encoding="ascii")


def make_fixture() -> tuple[Path, dict[str, Path]]:
    root = FIXTURES / uuid.uuid4().hex
    root.mkdir(parents=True)
    probe = root / "probe.txt"
    probe.write_bytes(b"fixture-write-probe")
    if probe.read_bytes() != b"fixture-write-probe":
        raise RuntimeError("FIXTURE_ROOT_NOT_WRITABLE_AND_READABLE")
    probe.unlink()
    marker = {"record_type": "SIGNALFORGE_OWNER_AUTHORIZATION_FIXTURE", "fixture_only": True,
              "fixture_id": root.name}
    write_json(root / "owner_authorization_fixture_v100.json", marker)

    registry = root / "registry"
    shutil.copytree(CANONICAL_REGISTRY, registry)
    batch_dir = root / "batches/sustain103-june27-canary"
    batch_dir.mkdir(parents=True)
    manifest_path = batch_dir / "batch_manifest.json"
    prefix_path = batch_dir / "accepted_prefix_reference.json"
    preflight_path = batch_dir / "preflight_manifest.json"
    shutil.copy2(BATCH / "batch_manifest_june27_successor_v110.json", manifest_path)
    shutil.copy2(BATCH / "accepted_prefix_reference_v110.json", prefix_path)
    shutil.copy2(BATCH / "preflight_manifest.json", preflight_path)
    controller_path = root / "v112_controller_copy.py"
    shutil.copy2(REPO / "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v112.py", controller_path)

    permit_path = root / "permit_decision.json"
    live_path = batch_dir / "live_decision.json"
    permit_bad = b"$Draft = $PermitDraft\r\n"
    live_bad = b"$Draft = $LiveDraft\r\n"
    permit_path.write_bytes(permit_bad)
    live_path.write_bytes(live_bad)
    permit_preserved = root / "evidence/invalid_permit.txt"
    live_preserved = root / "evidence/invalid_live.txt"
    permit_preserved.parent.mkdir(parents=True)
    permit_preserved.write_bytes(permit_bad)
    live_preserved.write_bytes(live_bad)

    envelope = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    manifest = envelope["manifest"]
    plan = manifest["plan"]
    permit = plan["permit"]
    permit["governance_context"] = {"authorization_path": str(live_path.resolve()),
                                    "registry_root": str(registry.resolve()),
                                    "prefix_reference_path": str(prefix_path.resolve())}
    permit["controller_path"] = str(controller_path.resolve())
    permit["controller_sha256"] = file_sha(controller_path)
    permit["expires_epoch"] = int(time.time()) + 86400
    plan["permit_sha256"] = owner_cli.digest(permit)
    manifest["plan_sha256"] = owner_cli.digest(plan)
    envelope["sha256"] = owner_cli.digest(manifest)
    write_json(manifest_path, envelope)

    relative = lambda path: path.resolve().relative_to(root.resolve()).as_posix()
    spec = {"paths": {"manifest": relative(manifest_path), "prefix": relative(prefix_path),
                       "preflight": relative(preflight_path), "registry": relative(registry),
                       "permit_destination": relative(permit_path), "live_destination": relative(live_path),
                       "permit_preserved": relative(permit_preserved), "live_preserved": relative(live_preserved),
                       "controller": relative(controller_path)},
            "replaceable_sha256": {"permit": file_sha(permit_path), "live": file_sha(live_path)},
            "test_capacity": {"fixture_only": True, "capacity_passed": True,
                              "available_bytes": 200 * 1024**3, "required_free_bytes": 160 * 1024**3,
                              "hard_floor_bytes": 70 * 1024**3, "reserve_bytes": 5 * 1024**3}}
    write_json(root / "action_context.json", spec)
    return root, {"manifest": manifest_path, "prefix": prefix_path, "registry": registry,
                  "permit": permit_path, "live": live_path, "controller": controller_path,
                  "permit_preserved": permit_preserved, "live_preserved": live_preserved}


def run_owner_cli(root: Path, input_text: str, *, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    if not PWSH:
        raise RuntimeError("POWERSHELL_REQUIRED")
    env = os.environ.copy()
    env["SIGNALFORGE_FIXTURE_SCRIPTED_INPUT"] = "1"
    if extra_env:
        env.update(extra_env)
    return subprocess.run([PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                           str(REPO / "tools/workflow/owner_authorize.ps1"), "-Action", "June27Canary",
                           "-FixtureRoot", str(root)], input=input_text, text=True, capture_output=True,
                          cwd=REPO, env=env, timeout=60)


def approval_input(root: Path, *, permit: str = "APPROVE", live: str = "APPROVE") -> str:
    spec = json.loads((root / "action_context.json").read_text())
    permit_hash = spec["replaceable_sha256"]["permit"]
    live_hash = spec["replaceable_sha256"]["live"]
    lines = ["Tony Greener", "Tony Greener", f"{permit} PERMIT_ISSUANCE", "Fixture permit decision test",
             f"{live} LIVE_PRODUCTION_CONTINUATION", "Fixture live decision test",
             f"PRESERVE AND REPLACE permit_decision.json {permit_hash}",
             f"PRESERVE AND REPLACE live_decision.json {live_hash}"]
    return "\n".join(lines) + "\n"


class OwnerAuthorizationWorkflowTests(unittest.TestCase):
    def test_owner_cli_records_two_separate_fixture_decisions_and_real_validator_accepts_live_record(self) -> None:
        root, paths = make_fixture()
        result = run_owner_cli(root, approval_input(root))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        pair = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertTrue(pair["fixture_only"])
        self.assertFalse(pair["production_operation_executed"])
        permit = json.loads(paths["permit"].read_text())
        live = json.loads(paths["live"].read_text())
        self.assertEqual(permit["decision_type"], "PERMIT_ISSUANCE")
        self.assertEqual(live["decision_type"], "LIVE_PRODUCTION_CONTINUATION")
        self.assertTrue(permit["scope"]["permit_issuance_authorized"])
        self.assertFalse(permit["scope"]["production_authority_granted"])
        self.assertTrue(live["scope"]["production_authority_granted"])
        self.assertTrue(live["scope"]["fixture_only"])
        self.assertEqual(live["scope"]["permit_issuance_decision_sha256"], file_sha(paths["permit"]))
        for path, record, physical_key in ((paths["permit"], permit, "permit_physical_sha256"),
                                           (paths["live"], live, "live_physical_sha256")):
            self.assertEqual(record["record_sha256"], owner_cli.digest({**record, "record_sha256": None}))
            self.assertEqual(file_sha(path), pair[physical_key])

        manifest = json.loads(paths["manifest"].read_text())["manifest"]
        cmd = [str(PYTHON), "-B", "-m", "tools.workflow.historical_replay.sustain103_june27_one_date_successor_v112",
               "controller", "--repo", str(REPO), "--registry", str(paths["registry"]),
               "--batch", str(paths["manifest"]), "--plan-sha256", manifest["plan_sha256"],
               "--authorization", str(paths["live"]), "--prefix-reference", str(paths["prefix"]), "--validate-only"]
        checked = subprocess.run(cmd, text=True, capture_output=True, cwd=REPO, timeout=60)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        payload = json.loads(checked.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["decision"], "CHILD_CONTEXT_VALIDATED_NO_ADMISSION")
        self.assertFalse(payload["lease_created"])
        self.assertFalse(payload["worker_launched"])
        self.assertFalse(payload["reconstruction_executed"])

    def test_owner_cli_idempotently_verifies_complete_pair_without_new_decision(self) -> None:
        root, paths = make_fixture()
        first = run_owner_cli(root, approval_input(root))
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = (file_sha(paths["permit"]), file_sha(paths["live"]))
        second = run_owner_cli(root, "")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("OWNER_AUTHORIZATION_RECORDS_VERIFIED_AND_REUSED", second.stdout)
        self.assertEqual(before, (file_sha(paths["permit"]), file_sha(paths["live"])))

    def test_interrupted_between_decisions_resumes_with_fresh_live_owner_action(self) -> None:
        root, paths = make_fixture()
        ctx = owner_cli._fixture_context(root, REPO)
        evidence = owner_cli._validate_context(ctx)
        owner = {"full_identity": "Tony Greener", "stable_owner_identifier": "Tony Greener"}
        permit = owner_cli.build_decision(ctx=ctx, evidence=evidence, decision_type="PERMIT_ISSUANCE",
                                          decision="APPROVE", owner=owner, rationale="Fixture permit decision")
        expected = owner_cli.sha_bytes(json.dumps(permit, sort_keys=True, indent=2, ensure_ascii=True).encode("ascii") + b"\n")
        published = owner_cli._atomic_publish(
            permit, paths["permit"], "permit", ctx,
            input_fn=lambda prompt: f"PRESERVE AND REPLACE permit_decision.json {ctx['replaceable_sha256']['permit']}")
        self.assertEqual(published, expected)
        live_old = ctx["replaceable_sha256"]["live"]
        answers = "\n".join(["Tony Greener", "Tony Greener", "APPROVE LIVE_PRODUCTION_CONTINUATION",
                             "Fresh owner action after interrupted second decision",
                             f"PRESERVE AND REPLACE live_decision.json {live_old}"]) + "\n"
        result = run_owner_cli(root, answers)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        permit_after = json.loads(paths["permit"].read_text())
        live = json.loads(paths["live"].read_text())
        self.assertEqual(file_sha(paths["permit"]), expected)
        self.assertEqual(live["scope"]["permit_issuance_decision_sha256"], file_sha(paths["permit"]))
        self.assertEqual(live["scope"]["permit_issuance_decision_path"], str(paths["permit"].resolve()))
        self.assertTrue(permit_after["scope"]["permit_issuance_authorized"])
        self.assertIn("LIVE_OWNER_DECISION_RECORDED_AFTER_PRIOR_PERMIT_DECISION", result.stdout)

    def test_wrong_owner_identity_fails_before_any_publication(self) -> None:
        root, paths = make_fixture()
        result = run_owner_cli(root, "Not Tony\nNot Tony\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("OWNER_IDENTITY_ATTESTATION_MISMATCH", result.stderr)
        self.assertTrue(paths["permit"].read_bytes().startswith(b"$Draft"))
        self.assertTrue(paths["live"].read_bytes().startswith(b"$Draft"))

    def test_malformed_destination_without_matching_preservation_copy_fails_closed(self) -> None:
        root, paths = make_fixture()
        paths["permit_preserved"].write_bytes(b"different bytes")
        result = run_owner_cli(root, approval_input(root))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MALFORMED_DESTINATION_NOT_EXACTLY_PRESERVED", result.stderr)
        self.assertTrue(paths["permit"].read_bytes().startswith(b"$Draft"))

    def test_wrong_disposition_phrase_preserves_invalid_targets(self) -> None:
        root, paths = make_fixture()
        text = approval_input(root).replace("PRESERVE AND REPLACE permit_decision.json", "REPLACE permit_decision.json")
        result = run_owner_cli(root, text)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MALFORMED_DESTINATION_DISPOSITION_NOT_CONFIRMED", result.stderr)
        self.assertTrue(paths["permit"].read_bytes().startswith(b"$Draft"))
        self.assertTrue(paths["live"].read_bytes().startswith(b"$Draft"))

    def test_rejected_decisions_are_separate_and_carry_no_authority(self) -> None:
        root, paths = make_fixture()
        result = run_owner_cli(root, approval_input(root, permit="REJECT", live="REJECT"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        permit = json.loads(paths["permit"].read_text())
        live = json.loads(paths["live"].read_text())
        self.assertEqual(permit["decision"], "REJECT")
        self.assertEqual(live["decision"], "REJECT")
        self.assertFalse(permit["scope"]["permit_issuance_authorized"])
        self.assertFalse(live["scope"]["production_authority_granted"])

    def test_live_approval_cannot_follow_rejected_permit(self) -> None:
        root, paths = make_fixture()
        result = run_owner_cli(root, approval_input(root, permit="REJECT", live="APPROVE"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("LIVE_APPROVAL_CANNOT_FOLLOW_REJECTED_PERMIT_DECISION", result.stderr)
        self.assertTrue(paths["permit"].read_bytes().startswith(b"$Draft"))

    def test_expired_permit_and_stale_registry_fail_before_owner_prompt(self) -> None:
        root, paths = make_fixture()
        envelope = json.loads(paths["manifest"].read_text())
        envelope["manifest"]["plan"]["permit"]["expires_epoch"] = 1
        permit = envelope["manifest"]["plan"]["permit"]
        envelope["manifest"]["plan"]["permit_sha256"] = owner_cli.digest(permit)
        envelope["manifest"]["plan_sha256"] = owner_cli.digest(envelope["manifest"]["plan"])
        envelope["manifest"]["plan_sha256"] = envelope["manifest"]["plan_sha256"]
        envelope["sha256"] = owner_cli.digest(envelope["manifest"])
        write_json(paths["manifest"], envelope)
        ctx = owner_cli._fixture_context(root, REPO)
        with self.assertRaisesRegex(owner_cli.OwnerAuthorizationBlocked, "PREPARED_SCOPE_OR_PERMIT_EXPIRY_INVALID"):
            owner_cli._validate_context(ctx)

    def test_stale_or_corrupt_registry_snapshot_fails_closed(self) -> None:
        root, paths = make_fixture()
        event = next(paths["registry"].glob("00000001_*.json"))
        event.write_text(event.read_text(encoding="utf-8") + " ", encoding="utf-8")
        ctx = owner_cli._fixture_context(root, REPO)
        with self.assertRaisesRegex(owner_cli.OwnerAuthorizationBlocked, "ACCEPTED_AUTHORITY_VERIFICATION_FAILED"):
            owner_cli._validate_context(ctx)

    def test_cancellation_before_decision_leaves_destinations_untouched(self) -> None:
        root, paths = make_fixture()
        result = run_owner_cli(root, "Tony Greener\nTony Greener\nAPPROVE PERMIT_ISSUANCE\n\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("OWNER_INPUT_CANCELLED_OR_EMPTY", result.stderr)
        self.assertTrue(paths["permit"].read_bytes().startswith(b"$Draft"))
        self.assertTrue(paths["live"].read_bytes().startswith(b"$Draft"))

    def test_atomic_lock_collision_fails_without_overwrite(self) -> None:
        root, paths = make_fixture()
        ctx = owner_cli._fixture_context(root, REPO)
        evidence = owner_cli._validate_context(ctx)
        owner = {"full_identity": "Tony Greener", "stable_owner_identifier": "Tony Greener"}
        record = owner_cli.build_decision(ctx=ctx, evidence=evidence, decision_type="PERMIT_ISSUANCE",
                                          decision="APPROVE", owner=owner, rationale="Fixture lock test")
        lock = paths["permit"].with_name(paths["permit"].name + ".owner-auth.lock")
        lock.write_text("interrupted writer", encoding="ascii")
        with self.assertRaisesRegex(owner_cli.OwnerAuthorizationBlocked, "PUBLICATION_LOCK_EXISTS"):
            owner_cli._atomic_publish(record, paths["permit"], "permit", ctx,
                                      input_fn=lambda prompt: f"PRESERVE AND REPLACE permit_decision.json {ctx['replaceable_sha256']['permit']}")
        self.assertTrue(paths["permit"].read_bytes().startswith(b"$Draft"))

    def test_interrupted_pending_write_is_preserved_and_never_promoted_implicitly(self) -> None:
        from unittest.mock import patch

        root, paths = make_fixture()
        ctx = owner_cli._fixture_context(root, REPO)
        evidence = owner_cli._validate_context(ctx)
        owner = {"full_identity": "Tony Greener", "stable_owner_identifier": "Tony Greener"}
        record = owner_cli.build_decision(ctx=ctx, evidence=evidence, decision_type="PERMIT_ISSUANCE",
                                          decision="APPROVE", owner=owner, rationale="Fixture interruption test")
        real_write = owner_cli.write_exclusive_durable

        def interrupted(path: Path, payload: bytes) -> None:
            if ".pending-" in path.name:
                path.write_bytes(payload[:24])
                raise OSError("fixture injected interruption")
            real_write(path, payload)

        confirm = lambda prompt: f"PRESERVE AND REPLACE permit_decision.json {ctx['replaceable_sha256']['permit']}"
        with patch.object(owner_cli, "write_exclusive_durable", side_effect=interrupted):
            with self.assertRaisesRegex(OSError, "injected interruption"):
                owner_cli._atomic_publish(record, paths["permit"], "permit", ctx, input_fn=confirm)
        orphans = list((root / "interrupted_publications").glob("*.tmp"))
        self.assertEqual(len(orphans), 1)
        self.assertNotEqual(file_sha(orphans[0]), file_sha(paths["permit_preserved"]))
        self.assertTrue(paths["permit"].read_bytes().startswith(b"$Draft"))

    def test_fixture_mode_rejects_path_outside_isolated_root_and_missing_marker(self) -> None:
        with self.assertRaisesRegex(owner_cli.OwnerAuthorizationBlocked, "FIXTURE_ROOT_OUTSIDE_ISOLATED"):
            owner_cli._fixture_context(REPO / "artifacts/current_run", REPO)

    def test_unattended_production_invocation_is_rejected_before_writes(self) -> None:
        permit_path = PREP / "permit_issuance_decision_v100.json"
        live_path = BATCH / "june27_live_continuation_authorization.json"
        before = (file_sha(permit_path), file_sha(live_path))
        if not PWSH:
            self.fail("POWERSHELL_REQUIRED")
        result = subprocess.run([PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                 str(REPO / "tools/workflow/owner_authorize.ps1"), "-Action", "June27Canary"],
                                input="", text=True, capture_output=True, cwd=REPO, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("OWNER_INTERACTIVE_CONSOLE_REQUIRED", result.stderr)
        self.assertEqual(before, (file_sha(permit_path), file_sha(live_path)))


if __name__ == "__main__":
    unittest.main()
