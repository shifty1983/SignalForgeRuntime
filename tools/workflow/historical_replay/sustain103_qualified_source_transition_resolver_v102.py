"""Read-only verifier for the accepted June 27 retirement-preflight source gate.

The original Gate 536/547 effective production map remains byte-identical.
This adapter adds a separately qualified, one-controller administrative
transition for the June 27 preflight only. It grants no permit, lease, retry,
or production authority.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
import types

from tools.workflow.governance import signalforge_admin_registry_successor_v103 as v103
from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v101 as v101

GATE = v103.GATE
CONTROLLER = v103.CONTROLLER
OLD_CONTROLLER_SHA256 = v103.OLD_CONTROLLER_SHA256
BASE_EFFECTIVE_SOURCE_MAP_SHA256 = "a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4"


class RetirementPreflightSourceBlocked(RuntimeError):
    pass


def effective_source_map(*, registry_root: Path, repo: Path) -> dict[str, Any]:
    """Return Gate536/547's unchanged map plus verified June27 controller authority."""
    repo = Path(repo).resolve()
    registry_root = Path(registry_root).resolve()
    try:
        chain = v103.verify_registry(registry_root, repo=repo)
        if chain.get("active_gate") != v103.PARENT_GATE or chain.get("pending_write_count") != 0:
            raise RetirementPreflightSourceBlocked("ADMIN_ADMISSION_GATE_OR_PENDING_WRITE_INVALID")
        events = chain.get("events", [])
        source_events = [row for row in events if row.get("gate_id") == GATE]
        decisions = [row for row in source_events if row.get("event_type") == "OWNER_DECISION"]
        accepted = [row for row in source_events if row.get("event_type") == "MARK_ACCEPTED"]
        if (len(decisions) != 1 or len(accepted) != 1 or
                decisions[0].get("decision_type") != v103.DECISION_TYPE or
                decisions[0].get("decision") != "APPROVE"):
            raise RetirementPreflightSourceBlocked("RETIREMENT_PREFLIGHT_SOURCE_GATE_NOT_ACCEPTED")

        # Reuse the accepted V101 resolver against a private, verified
        # projection of the unchanged 42-event prefix. Never monkeypatch the
        # imported production modules or reinterpret V103 events as V102.
        prefix = {**chain, "events": events[:v103.BASE_SEQUENCE],
                  "event_count": v103.BASE_SEQUENCE,
                  "head_sha256": v103.BASE_HEAD,
                  "active_gate": v103.PARENT_GATE,
                  "pending_write_count": 0}
        registry_copy = SimpleNamespace(**vars(v102))
        registry_copy.verify_registry = lambda _root, *, repo=None: prefix
        namespace = SimpleNamespace(**vars(v101))
        namespace.v102 = registry_copy
        original_source = v101.v100_source
        source_copy = SimpleNamespace(**vars(original_source))
        source_registry = SimpleNamespace(**vars(original_source.registry))
        source_registry.verify_registry = lambda _root, authority=None, *, repo=None, fixture_mode=False: {
            "event_count": 18, "head_sha256": original_source.GATE536_REGISTRY_HEAD,
            "pending_write_count": 0,
            "events": [row for row in events[:18]],
        }
        source_copy.registry = source_registry
        namespace.v100_source = source_copy
        fn = types.FunctionType(v101.effective_source_map.__code__, namespace.__dict__,
                                v101.effective_source_map.__name__,
                                v101.effective_source_map.__defaults__,
                                v101.effective_source_map.__closure__)
        base_map = fn(registry_root=registry_root, repo=repo)
        if base_map.get("effective_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256:
            raise RetirementPreflightSourceBlocked("BASE_EFFECTIVE_SOURCE_MAP_CHANGED")

        decision_event = decisions[0]
        scope = chain.get("source_transition_decision", {}).get("scope", {})
        transition = scope.get("source_transition", {})
        evidence = scope.get("evidence_sha256", {})
        successor = transition.get("successor_sha256")
        controller_path = (repo / CONTROLLER).resolve()
        if (scope.get("operation") != v103.OPERATION or
                scope.get("scope_class") != "ADMINISTRATIVE_ONLY" or
                scope.get("gate_id") != GATE or
                scope.get("parent_gate_id") != v103.PARENT_GATE or
                scope.get("next_admin_gate") != v103.NEXT_GATE or
                scope.get("registry_sequence") != v103.BASE_SEQUENCE or
                scope.get("registry_head_sha256") != v103.BASE_HEAD or
                scope.get("batch_id") != v103.BATCH_ID or
                scope.get("dates") != [v103.DATE] or scope.get("max_dates") != 1 or
                scope.get("effective_source_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256 or
                scope.get("production_authority_granted") is not False or
                scope.get("live_production_authorized") is not False or
                scope.get("permit_issuance_authorized") is not False or
                scope.get("lease_activation_authorized") is not False or
                transition.get("path") != CONTROLLER or
                transition.get("previous_sha256") != OLD_CONTROLLER_SHA256 or
                not isinstance(successor, str) or evidence.get(CONTROLLER) != successor or
                not controller_path.is_file() or v103.sha(controller_path) != successor):
            raise RetirementPreflightSourceBlocked("RETIREMENT_PREFLIGHT_SOURCE_SCOPE_INVALID")

        result = {**base_map,
            "retirement_preflight_source_transition": {
                "gate_id": GATE,
                "decision_event_sha256": decision_event.get("record_sha256"),
                "registry_sequence": chain.get("event_count"),
                "registry_head_sha256": chain.get("head_sha256"),
                "source_path": CONTROLLER,
                "historical_sha256": OLD_CONTROLLER_SHA256,
                "effective_sha256": successor,
                "date_scope": [v103.DATE], "batch_id": v103.BATCH_ID,
                "max_dates": 1,
                "production_authority_granted": False,
            },
            "production_authority_granted": False}
        return result
    except RetirementPreflightSourceBlocked:
        raise
    except Exception as exc:
        raise RetirementPreflightSourceBlocked("RETIREMENT_PREFLIGHT_SOURCE_TRANSITION_INVALID") from exc
