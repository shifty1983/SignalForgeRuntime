"""Rebuild and bind accepted release context inside each v111 child process.

The paths passed by the controller are locators only. The v111 manifest
validator and release resolver re-verify the owner decision, release,
source map, date scope, exception lineage, permit, and prefix before the
process-local qualification context is installed.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable


class ReleaseContextHandoffBlocked(RuntimeError):
    pass


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("utf-8")


def bind_child_context(*, manifest_path: Path, plan_sha256: str,
                       authorization_path: Path, registry_root: Path,
                       prefix_reference_path: Path, repo: Path,
                       allowed_phases: tuple[str, ...], validator: Callable[..., dict[str, Any]],
                       release_resolver: Any, batch_module: Any) -> dict[str, Any]:
    """Validate from authoritative evidence, then bind context in this process."""
    repo = Path(repo).resolve()
    manifest_path = Path(manifest_path).resolve()
    authorization_path = Path(authorization_path).resolve()
    registry_root = Path(registry_root).resolve()
    prefix_reference_path = Path(prefix_reference_path).resolve()

    validation = validator(manifest_path=manifest_path, plan_sha256=plan_sha256,
        authorization_path=authorization_path, registry_root=registry_root,
        prefix_reference_path=prefix_reference_path, repo=repo,
        allowed_phases=allowed_phases)

    try:
        envelope = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        manifest = envelope["manifest"]
        plan = manifest["plan"]
        permit = plan["permit"]
        context = permit["governance_context"]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ReleaseContextHandoffBlocked("CHILD_RELEASE_CONTEXT_MANIFEST_INVALID") from exc

    if (not isinstance(manifest, dict) or not isinstance(plan, dict) or
            not isinstance(permit, dict) or not isinstance(context, dict) or
            envelope.get("sha256") != hashlib.sha256(_canonical(manifest)).hexdigest() or
            manifest.get("plan_sha256") != plan_sha256 or
            hashlib.sha256(_canonical(plan)).hexdigest() != plan_sha256 or
            plan.get("dates") != ["2023-06-27"] or plan.get("limit") != 1 or
            permit.get("dates") != ["2023-06-27"] or
            permit.get("lineage_kind") != "JUNE27_EXCEPTIONAL_SUCCESSOR_CANARY" or
            context.get("authorization_path") != str(authorization_path) or
            context.get("registry_root") != str(registry_root) or
            context.get("prefix_reference_path") != str(prefix_reference_path)):
        raise ReleaseContextHandoffBlocked("CHILD_RELEASE_CONTEXT_SCOPE_OR_DIGEST_MISMATCH")

    mapping = release_resolver.effective_source_map(
        registry_root=registry_root, repo=repo, source_root=repo)
    expected_map = permit.get("effective_source_map_sha256")
    if (not isinstance(expected_map, str) or
            mapping.get("effective_map_sha256") != expected_map or
            expected_map != release_resolver.BASE_EFFECTIVE_SOURCE_MAP_SHA256):
        raise ReleaseContextHandoffBlocked("CHILD_RELEASE_CONTEXT_SOURCE_MAP_MISMATCH")

    release_resolver.bind_qualification_context(mapping,
        registry_root=registry_root, repo=repo, source_root=repo,
        batch_id=plan.get("batch_id"), max_dates=plan.get("limit"))
    batch_module.release_qualification = release_resolver.qualification
    return validation
