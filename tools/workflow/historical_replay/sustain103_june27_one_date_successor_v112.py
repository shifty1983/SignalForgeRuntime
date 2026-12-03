"""v112 registry-consumer compatibility entrypoint for the bounded June 27 path.

This module does not grant authority. It binds the already accepted v111
release resolver into the original capacity controller in each process, then
delegates to the v111 manifest, admission, controller, and worker validators.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
sys.dont_write_bytecode = True

from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
from tools.workflow.historical_replay import production_immutable_reference_receipt_v100 as receipt
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as v111
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver

# The accepted v111 one-date adapter imports the earlier v100 controller. Its
# accepted runtime release already binds v101 as the current predecessor-aware
# controller. Replace only that module reference in this versioned entrypoint;
# all invoked controller/storage implementations remain the original v101
# implementations and their guards.
v111.batch = batch


def _configure_batch(entrypoint: Path, manifest_path: Path | None = None, *,
                     bind_controller_identity: bool = False) -> None:
    """Bind every capacity-module release callback in this fresh process."""
    entrypoint = Path(entrypoint).resolve()
    if bind_controller_identity:
        batch.__file__ = str(entrypoint)
    batch.release_sources = resolver
    batch.release_qualification = resolver.qualification
    batch.DateOwnedScratchRecoveryLifecycle.validate_receipt = resolver.rebind_receipt_validation(
        receipt.ImmutableReferenceQualifiedLifecycle.validate_receipt)
    if manifest_path is not None:
        path = Path(manifest_path).resolve()
        if not path.is_relative_to(ROOT / "artifacts") or path.is_symlink():
            raise v111.OneDateBlocked("SUCCESSOR_MANIFEST_PATH_INVALID")
        parent = path.parent
        if parent.name != "batches" and parent.parent.name != "batches":
            raise v111.OneDateBlocked("SUCCESSOR_MANIFEST_NOT_IN_OWNED_BATCH_DIRECTORY")
        batch.OUT = parent.parent if parent.name == "batches" else parent.parent.parent


def _bind_read_only(*, registry_root: Path, repo: Path, batch_id: str,
                    limit: int) -> dict[str, Any]:
    if batch_id != resolver.BATCH_ID or limit != 1:
        raise v111.OneDateBlocked("JUNE27_SINGLE_DATE_SCOPE_REQUIRED")
    mapping = resolver.effective_source_map(registry_root=registry_root, repo=repo,
                                           source_root=repo)
    resolver.bind_qualification_context(mapping, registry_root=registry_root, repo=repo,
        source_root=repo, batch_id=batch_id, max_dates=limit)
    return mapping


def _child_probe(args: argparse.Namespace, operation: str) -> dict[str, Any]:
    manifest = v111._read(args.batch, "BATCH_MANIFEST_INVALID")["manifest"]
    permit = manifest.get("plan", {}).get("permit", {})
    governance = permit.get("governance_context", {})
    registry_path = Path(args.registry).resolve() if args.registry else Path(
        governance.get("registry_root", "")).resolve()
    prefix_path = Path(args.prefix_reference).resolve() if args.prefix_reference else Path(
        governance.get("prefix_reference_path", "")).resolve()
    authorization_path = Path(args.authorization).resolve() if args.authorization else Path(
        governance.get("authorization_path", "")).resolve()
    if not all((registry_path, prefix_path, authorization_path)):
        raise v111.OneDateBlocked("CHILD_GOVERNANCE_LOCATORS_MISSING")
    allowed = ("PREFLIGHT_READY",) if operation == "controller" else ("RUNNING",)
    validation = v111.release_context_handoff.bind_child_context(
        manifest_path=args.batch, plan_sha256=args.plan_sha256 or manifest.get("plan_sha256"),
        authorization_path=authorization_path, registry_root=registry_path,
        prefix_reference_path=prefix_path, repo=args.repo, allowed_phases=allowed,
        validator=v111.validate_one_date_manifest, release_resolver=resolver,
        batch_module=batch)
    return {"decision": "CHILD_CONTEXT_VALIDATED_NO_ADMISSION", "operation": operation,
            "validation": validation, "lease_created": False, "worker_launched": False,
            "reconstruction_executed": False}


def _validate_worker_invocation(raw_argv: list[str], args: argparse.Namespace) -> None:
    """Validate the worker fields emitted by capacity controller fresh_worker().

    Keep the UUID and date scope identical to the downstream v111 worker
    contract. Counting the raw tokens also prevents argparse's normal
    last-option-wins behavior from hiding duplicate identity or date inputs.
    """
    for option, value, blocker in (
        ("--lease", args.lease, "WORKER_LEASE_ARGUMENT_REQUIRED"),
        ("--date", args.date, "WORKER_DATE_ARGUMENT_REQUIRED"),
    ):
        count = sum(token == option or token.startswith(option + "=") for token in raw_argv)
        if count != 1 or value is None:
            raise v111.OneDateBlocked(blocker + ":EXACTLY_ONE_REQUIRED")
    if not re.fullmatch(r"[0-9a-f]{32}", args.lease):
        raise v111.OneDateBlocked("WORKER_LEASE_ID_INVALID")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        raise v111.OneDateBlocked("WORKER_DATE_FORMAT_INVALID")
    if args.date != v111.DATE:
        raise v111.OneDateBlocked("WORKER_DATE_SCOPE_MISMATCH")


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="June 27 v112 registry-compatible successor entrypoint")
    parser.add_argument("operation", nargs="?", choices=("preflight", "prepare", "execute", "controller", "worker"))
    parser.add_argument("--controller", dest="controller_flag", action="store_true")
    parser.add_argument("--worker", dest="worker_flag", action="store_true")
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--batch", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--lease", type=str)
    parser.add_argument("--date", type=str)
    parser.add_argument("--plan-sha256")
    parser.add_argument("--authorization", type=Path)
    parser.add_argument("--prefix-reference", type=Path)
    parser.add_argument("--max-dates", type=int, default=1)
    parser.add_argument("--batch-id", default="sustain103-june27-canary")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--live-authorized", action="store_true")
    args, _remainder = parser.parse_known_args(raw_argv)
    operation = args.operation
    if operation is None:
        if args.controller_flag and not args.worker_flag:
            operation = "controller"
        elif args.worker_flag and not args.controller_flag:
            operation = "worker"
    if operation is None:
        parser.error("an operation or exactly one child flag is required")
    repo = Path(args.repo).resolve()
    if repo != ROOT:
        raise SystemExit("REPOSITORY_IDENTITY_MISMATCH")
    entrypoint = Path(__file__).resolve()
    _configure_batch(entrypoint, args.batch,
        bind_controller_identity=operation in ("controller", "worker", "execute"))
    try:
        if operation == "worker":
            _validate_worker_invocation(raw_argv, args)
        if operation == "preflight":
            if not all((args.registry, args.state, args.output)):
                raise v111.OneDateBlocked("REQUIRED_PREFLIGHT_ARGUMENT_MISSING")
            _bind_read_only(registry_root=args.registry, repo=repo,
                            batch_id=args.batch_id, limit=args.max_dates)
            governance = batch.DispositionVolumeGovernance(args.state)
            manifest = batch.preflight(args.batch_id, args.max_dates, governance)
            # The capacity preflight verifies its historical controller source
            # under its original __file__. Bind this wrapper only as the
            # successor controller identity after predecessor validation.
            manifest["plan"]["permit"]["controller_sha256"] = hashlib.sha256(entrypoint.read_bytes()).hexdigest()
            manifest["plan"]["source_pins"][entrypoint.relative_to(repo).as_posix()] = hashlib.sha256(
                entrypoint.read_bytes()).hexdigest()
            manifest["plan"]["permit_sha256"] = batch.digest(manifest["plan"]["permit"])
            manifest["plan_sha256"] = batch.digest(manifest["plan"])
            output = Path(args.output).resolve()
            if not output.is_relative_to(repo / "artifacts") or output.is_symlink():
                raise v111.OneDateBlocked("PREFLIGHT_OUTPUT_PATH_INVALID")
            batch.save_manifest(output, manifest)
            result = {"decision": "CAPACITY_CAPPED_PRODUCTION_BATCH_" + manifest["phase"],
                "is_ready": manifest["phase"] == "PREFLIGHT_READY", "selected_dates": manifest["selected_dates"],
                "hard_stop_before": "2023-06-28", "accepted_date_count": manifest["accepted_date_count"],
                "capacity": manifest["capacity"], "blockers": manifest["blockers"],
                "manifest_path": str(output), "plan_sha256": manifest["plan_sha256"],
                "lease_created": False, "worker_launched": False,
                "reconstruction_executed": False}
        elif operation == "prepare":
            if not all((args.batch, args.registry, args.state)):
                raise v111.OneDateBlocked("REQUIRED_PREPARATION_ARGUMENT_MISSING")
            mapping = _bind_read_only(registry_root=args.registry, repo=repo,
                                      batch_id=args.batch_id, limit=args.max_dates)
            result = v111.bind_one_date_preflight(preflight_manifest_path=args.batch,
                registry_root=args.registry, storage_state_path=args.state, repo=repo,
                controller_path=entrypoint)
            result["accepted_registry_head"] = mapping["successor_release_source_map"].get("registry_head_sha256")
        elif operation in ("controller", "worker") and args.validate_only:
            result = _child_probe(args, operation)
        elif operation == "execute":
            if not all((args.batch, args.plan_sha256, args.authorization, args.registry,
                        args.prefix_reference)):
                raise v111.OneDateBlocked("REQUIRED_EXECUTION_ARGUMENT_MISSING")
            result = v111.execute_one_date(manifest_path=args.batch, plan_sha256=args.plan_sha256,
                authorization_path=args.authorization, registry_root=args.registry,
                prefix_reference_path=args.prefix_reference, repo=repo,
                live_authorized=args.live_authorized, controller_script=entrypoint)
        else:
            if args.batch is None:
                raise v111.OneDateBlocked("CHILD_BATCH_REQUIRED")
            # Keep the original child path and its v111 validators; no context is
            # passed through globals across this process boundary.
            return v111.main(raw_argv)
        print(json.dumps(result, sort_keys=True))
        return 0
    except Exception as exc:
        print(json.dumps({"decision": "BLOCKED", "blocker": f"{type(exc).__name__}:{exc}"},
                         sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
