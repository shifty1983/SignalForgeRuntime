"""Isolated successor-context handoff over the accepted v112 entrypoint.

The wrapper adds no decision logic for Stage 02-13. In production it requires
the canonical successor registry and real OwnerAuthority. Its explicit test
trust-root branch is confined to a marked artifacts/srjpf test root and is
never accepted by OwnerAuthority.
"""
from __future__ import annotations

import json
import contextlib
import io
import os
from pathlib import Path
import sys
from typing import Any

ROOT = Path(os.environ.get("SIGNALFORGE_REPO_ROOT", Path(__file__).resolve().parents[3])).resolve()
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tools.workflow.governance import signalforge_streamlined_successor_registry_v100 as registry
from tools.workflow.historical_replay import signalforge_streamlined_runtime_context_v100 as runtime_context
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as v111
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v112 as v112


def _manifest_context(args: list[str]) -> tuple[Path, Path, dict[str, Any]]:
    manifest_arg = None
    explicit_context = None
    for index, token in enumerate(args):
        if token == "--batch" and index + 1 < len(args):
            manifest_arg = Path(args[index + 1])
        elif token == "--successor-context" and index + 1 < len(args):
            explicit_context = Path(args[index + 1])
    if manifest_arg is None:
        raise runtime_context.RuntimeContextBlocked("SUCCESSOR_CONTEXT_BATCH_REQUIRED")
    manifest_path = manifest_arg.resolve()
    try:
        envelope = json.loads(manifest_path.read_bytes())
        permit = envelope["manifest"]["plan"]["permit"]
        context_path = Path(permit["streamlined_context_path"]).resolve()
        base_registry = Path(permit["governance_context"]["registry_root"]).resolve()
        prefix = Path(permit["governance_context"]["prefix_reference_path"]).resolve()
        authorization = Path(permit["governance_context"]["authorization_path"]).resolve()
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise runtime_context.RuntimeContextBlocked("SUCCESSOR_CONTEXT_MANIFEST_INVALID") from exc
    if explicit_context is not None and explicit_context.resolve() != context_path:
        raise runtime_context.RuntimeContextBlocked("SUCCESSOR_CONTEXT_LOCATOR_CONFLICT")
    return manifest_path, context_path, {"base_registry": base_registry,
        "prefix": prefix, "authorization": authorization}


def _bind(args: list[str]):
    manifest_path, context_path, locators = _manifest_context(args)
    preliminary = json.loads(context_path.read_bytes())
    fixture_only = preliminary.get("fixture_only") is True
    if fixture_only:
        root = Path(preliminary.get("test_trust_root_path", "")).resolve()
        authority = registry.IsolatedTestTrustRoot(root)
        state_root = Path(preliminary.get("state_root", "")).resolve()
        isolated = registry.TEST_ROOT_PARENT.resolve()
        if (not root.is_relative_to(isolated) or not state_root.is_relative_to(root) or
                not (root / registry.TEST_ROOT_RECORD).is_file()):
            raise runtime_context.RuntimeContextBlocked("TEST_CONTEXT_OR_STORAGE_NOT_ISOLATED")
    else:
        authority = registry.OwnerAuthority(repo=ROOT)
        state_root = None
    adapter = runtime_context.SuccessorContextResolver(context_path=context_path,
        manifest_path=manifest_path, base_registry_root=locators["base_registry"],
        prefix_reference_path=locators["prefix"], authorization_path=locators["authorization"],
        repo=ROOT, authority=authority)
    verified = adapter.verify()
    if fixture_only:
        _bind_test_storage(state_root)
    v112.resolver = adapter
    v112.__file__ = str(Path(__file__).resolve())
    v111.successor_release = adapter
    v111.verify_exception_authority = adapter.verify_exception_authority
    v111.verify_effective_source_authority = adapter.verify_effective_source_authority
    _install_fresh_lineage_reservation(verified)
    # v111's legacy reservation adapter writes sequence 1/2 lineage. The
    # candidate installs the sequence-3 transaction above, so prevent the
    # legacy adapter from replacing it later in controller startup.
    v111._install_exception_attempt_reservation = lambda: None
    return verified


def _install_fresh_lineage_reservation(verified: dict[str, Any]) -> None:
    """Add only the separately authorized sequence-3 reservation identity."""
    from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
    attempt_id = verified["permit"]["exception_attempt_id"]
    parents = ["b6d0a70da88a4888903ee5d6734b9158", "7762ceaa377644fd9b4ecda9a03e4f00"]
    prior_factory = batch.ProductionVolumeGovernance
    prior_state_factory = batch.state_governance

    def bind(governance):
        if getattr(governance, "_streamlined_lineage_v100", False):
            return governance
        prior_reserve = governance.reserve_date
        def reserve(lease_id, date, *, retry=False):
            lease = governance.snapshot()["leases"].get(lease_id)
            permit = lease.get("permit", {}) if isinstance(lease, dict) else {}
            if permit.get("exception_attempt_id") != attempt_id:
                return prior_reserve(lease_id, date, retry=retry)
            if (date != "2023-06-27" or retry or permit.get("dates") != ["2023-06-27"] or
                    permit.get("lineage_sequence") != 3 or permit.get("max_attempts") != 1 or
                    permit.get("retry_dates") != [] or permit.get("original_attempt_history") != {
                        "attempt_id": parents[0], "attempts": 1, "state": "FAILED_BLOCKED",
                        "max_attempts": 1, "retry_dates": []}):
                raise RuntimeError("FRESH_LINEAGE_RESERVATION_SCOPE_INVALID")
            if any(row.get("attempt_id") == attempt_id for other in governance.snapshot()["leases"].values()
                   for row in other.get("dates", {}).values()):
                raise RuntimeError("FRESH_LINEAGE_ATTEMPT_ALREADY_CONSUMED")
            with governance.transaction() as state:
                current = state["leases"].get(lease_id)
                if (current is None or current["permit"] != permit or
                        current.get("status") not in ("ADMITTED", "BETWEEN_DATES") or
                        current.get("active_date") is not None or current.get("dates", {}).get(date) or
                        permit.get("expires_epoch", 0) <= __import__("time").time()):
                    raise RuntimeError("FRESH_LINEAGE_LEASE_STATE_INVALID")
                governance._capacity(state)
                current["active_date"] = date
                current["status"] = "RUNNING"
                current["workers"] = []
                current["dates"][date] = {"state": "RUNNING", "attempts": 1,
                    "start_allocated": current["allocated_bytes"], "attempt_id": attempt_id,
                    "exceptional_lineage": {"sequence": 3, "parent_attempt_ids": parents,
                        "kind": "OWNER_AUTHORIZED_EXCEPTIONAL_ATTEMPT"}}
                current["publication"] = None
            return attempt_id
        governance.reserve_date = reserve
        governance._streamlined_lineage_v100 = True
        return governance

    def factory(*args, **kwargs):
        return bind(prior_factory(*args, **kwargs))
    def state_factory():
        return bind(prior_state_factory())
    batch.ProductionVolumeGovernance = factory
    batch.state_governance = state_factory


def _bind_test_storage(state_root: Path) -> None:
    """Test-only constructor boundary; original governance class still validates fixture mode."""
    from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import (
        DispositionVolumeGovernance as OriginalGovernance)
    from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
    root = Path(state_root).resolve()
    def construct(requested=None, *args, **kwargs):
        selected = root if requested is None else Path(requested).resolve()
        if selected != root or not selected.is_relative_to(registry.TEST_ROOT_PARENT.resolve()):
            raise RuntimeError("TEST_GOVERNANCE_ROOT_MISMATCH")
        if kwargs.get("fixture_mode", True) is not True:
            raise RuntimeError("TEST_FIXTURE_MODE_REQUIRED")
        kwargs["fixture_mode"] = True
        return OriginalGovernance(selected, *args, **kwargs)
    batch.DispositionVolumeGovernance = construct
    batch.state_governance = lambda: construct(root)
    original_lifecycle = batch.DateOwnedScratchRecoveryLifecycle
    original_reconstruct = original_lifecycle.reconstruct_once
    def stop_before_reconstruction(self, *args, **kwargs):
        # The accepted lifecycle contract exposes fixture mode directly on
        # the lifecycle instance; production uses `self.g` for storage.
        if getattr(self, "fixture", False) is not True:
            raise RuntimeError("TEST_STOP_REQUIRES_FIXTURE_GOVERNANCE")
        marker = root.parent / "reconstruction_boundary.json"
        record = {"fixture_only": True, "boundary": "BEFORE_RECONSTRUCT_ONCE_BODY",
                  "original_method_body_entered": False, "historical_reconstruction_executed": False}
        raw = registry.canonical(record) + b"\n"
        with marker.open("xb") as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        raise RuntimeError("TEST_ONLY_STOP_BEFORE_HISTORICAL_RECONSTRUCTION")
    original_lifecycle.reconstruct_once = stop_before_reconstruction
    def fixture_lifecycle(*args, **kwargs):
        governance = args[0] if args else kwargs.get("governance")
        if governance is None or governance.fixture_mode is not True:
            raise RuntimeError("TEST_LIFECYCLE_REQUIRES_FIXTURE_GOVERNANCE")
        kwargs["fixture_mode"] = True
        return original_lifecycle(*args, **kwargs)
    batch.DateOwnedScratchRecoveryLifecycle = fixture_lifecycle
    batch.terminal = lambda manifest, failure=None: 0 if manifest.get("phase") in ("PREFLIGHT_READY", "COMPLETE") else 1


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    clean: list[str] = []
    skip = False
    for token in args:
        if skip:
            skip = False
            continue
        if token == "--successor-context":
            skip = True
            continue
        clean.append(token)
    if "--successor-context" in args and skip:
        raise SystemExit("SUCCESSOR_CONTEXT_ARGUMENT_VALUE_REQUIRED")
    try:
        if args and args[0] in ("preflight", "prepare"):
            v112.__file__ = str(Path(__file__).resolve())
            return v112.main(clean)
        _bind(args)
        if args and args[0] == "execute":
            # v112's compatibility entrypoint reports the nested controller
            # return code in JSON but historically returned zero from its own
            # CLI. Preserve its output and propagate the controller failure
            # so automation cannot mistake a failed canary for success.
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                code = v112.main(clean)
            output = captured.getvalue()
            if output:
                print(output, end="" if output.endswith("\n") else "\n")
            if code != 0:
                return code
            try:
                result = json.loads(output.strip().splitlines()[-1])
            except (IndexError, json.JSONDecodeError):
                return 2
            nested = result.get("returncode")
            return int(nested) if type(nested) is int and nested != 0 else 0
        return v112.main(clean)
    except Exception as exc:
        print(json.dumps({"decision": "BLOCKED", "blocker": f"{type(exc).__name__}:{exc}"},
                         sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
