"""Read-only bridge from the accepted source map to the V102 admin chain.

The original source-transition resolver is intentionally immutable and knows
only the accepted V100 registry (events 1-18).  This adapter first validates
the complete V102 successor chain, then presents only that byte-identical
accepted prefix to the old resolver.  The adapter grants no execution
authority and never edits either registry.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tools.workflow.governance import signalforge_admin_decision_registry_v100 as v100
from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v100 as v100_source

ANCHOR_SEQUENCE = 18
ANCHOR_HEAD = "1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd"
EXPECTED_MAP_SHA256 = "a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4"
EXPECTED_SOURCE_INVENTORY_SHA256 = "329a774674c6a462d2c6e56903e6723877a9e1fcaa6598ece252154a9d0b7fb3"
EXPECTED_FORECAST_BINDING_SHA256 = "c486174f0f5a71ec2195a9744d3646dcc343ecbc02491c3afee0e984da9ac0dd"
_SOURCE_GATE = v102.GATE_SOURCE


class SourceTransitionSuccessorBlocked(RuntimeError):
    pass


def _accepted_prefix_projection(verified: dict[str, Any], *, root: Path) -> dict[str, Any]:
    events = verified.get("events", [])
    if (len(events) < ANCHOR_SEQUENCE or
            events[ANCHOR_SEQUENCE - 1].get("record_sha256") != ANCHOR_HEAD or
            verified.get("pending_write_count") != 0):
        raise SourceTransitionSuccessorBlocked("ACCEPTED_SOURCE_REGISTRY_PREFIX_INVALID")
    rows = [event for event in events if event.get("sequence", 0) <= ANCHOR_SEQUENCE]
    if len(rows) != ANCHOR_SEQUENCE:
        raise SourceTransitionSuccessorBlocked("ACCEPTED_SOURCE_REGISTRY_PREFIX_COUNT_INVALID")
    return {"event_count": ANCHOR_SEQUENCE, "head_sha256": ANCHOR_HEAD,
            "pending_write_count": 0, "events": rows}


def effective_source_map(*, registry_root: Path, repo: Path) -> dict[str, Any]:
    """Verify the complete successor registry and return the qualified map.

    The accepted V100 source-transition verifier is run against a temporary
    module namespace whose registry reader projects the first 18 already
    verified events.  It never observes V102 events as if they were V100
    records.  The V102 source-qualification decision must separately be
    accepted and bind the same effective map digest.
    """
    repo = Path(repo).resolve()
    registry_root = Path(registry_root).resolve()
    try:
        verified = v102.verify_registry(registry_root, repo=repo)
        projection = _accepted_prefix_projection(verified, root=registry_root)
        source_events = [event for event in verified["events"]
                         if event.get("gate_id") == _SOURCE_GATE]
        decisions = [event for event in source_events
                     if event.get("event_type") == "OWNER_DECISION"]
        accepted = [event for event in source_events
                    if event.get("event_type") == "MARK_ACCEPTED"]
        if len(decisions) != 1 or len(accepted) != 1 or decisions[0].get("decision") != "APPROVE":
            raise SourceTransitionSuccessorBlocked("SUCCESSOR_SOURCE_GATE_NOT_ACCEPTED")

        event = decisions[0]
        owner_ref = event.get("owner_decision_file", {})
        owner_path = (repo / owner_ref.get("path", "")).resolve()
        if (repo not in owner_path.parents or owner_path.is_symlink() or
                not owner_path.is_file() or v102._sha(owner_path) != owner_ref.get("sha256")):
            raise SourceTransitionSuccessorBlocked("SUCCESSOR_SOURCE_DECISION_EVIDENCE_INVALID")
        import json
        owner = json.loads(owner_path.read_text(encoding="utf-8-sig"))
        scope = owner.get("scope", {})
        if (scope.get("effective_source_map_sha256") != EXPECTED_MAP_SHA256 or
                scope.get("candidate_zip_sha256") != v100_source.SUCCESSOR_CANDIDATE_SHA256 or
                scope.get("source_inventory_sha256") != EXPECTED_SOURCE_INVENTORY_SHA256 or
                scope.get("forecast_binding_sha256") != EXPECTED_FORECAST_BINDING_SHA256 or
                scope.get("accepted_prefix_proof_sha256") != v102.ACCEPTED_PREFIX_SHA256 or
                owner.get("decision") != "APPROVE" or
                owner.get("decision_type") != "SOURCE_QUALIFICATION" or
                scope.get("production_authority_granted") is not False or
                (registry_root == (repo / "workflow/governance/decision_registry_v100").resolve() and
                 scope.get("fixture_only") is True)):
            raise SourceTransitionSuccessorBlocked("SUCCESSOR_SOURCE_DECISION_SCOPE_INVALID")

        # Use a private module namespace: do not monkeypatch the accepted V100
        # registry module or its global verification function.
        namespace = SimpleNamespace(**vars(v100_source))
        original_registry = v100_source.registry
        registry_projection = SimpleNamespace(**vars(original_registry))

        def verify_prefix_only(root: Path, authority=None, *, repo=None, fixture_mode=False):
            if Path(root).resolve() != (repo_path / "workflow/governance/decision_registry_v100").resolve():
                raise SourceTransitionSuccessorBlocked("HISTORICAL_SOURCE_REGISTRY_ROOT_MISMATCH")
            return projection

        repo_path = repo
        registry_projection.verify_registry = verify_prefix_only
        namespace.registry = registry_projection
        # The source-map function and the two transition verifiers share module
        # globals, so bind their unchanged code into the private namespace.
        import types
        for name in ("verify_gate547_transition", "verify_gate536_test_transition", "effective_source_map"):
            source_function = getattr(v100_source, name)
            setattr(namespace, name, types.FunctionType(source_function.__code__, namespace.__dict__,
                source_function.__name__, source_function.__defaults__, source_function.__closure__))
        adapted = namespace.effective_source_map
        mapping = adapted()
        if mapping.get("effective_map_sha256") != EXPECTED_MAP_SHA256:
            raise SourceTransitionSuccessorBlocked("EFFECTIVE_SOURCE_MAP_DIGEST_MISMATCH")
        return {**mapping, "successor_registry_sequence": verified["event_count"],
                "successor_registry_head_sha256": verified["head_sha256"],
                "source_decision_event_sha256": event["record_sha256"],
                "production_authority_granted": False}
    except SourceTransitionSuccessorBlocked:
        raise
    except Exception as exc:
        raise SourceTransitionSuccessorBlocked("SUCCESSOR_SOURCE_TRANSITION_VERIFICATION_FAILED") from exc
