from __future__ import annotations

"""Canonical concrete-strategy eligibility engine.

This is the new stable execution boundary. The ten concrete strategies are the
primary decision units. Legacy coarse family labels are downstream explanatory
metadata only.

The core never derives eligibility from symbol/underlying/date identity fields,
never substitutes summary regime/asset/option states for granular inputs, and
never invents missing legacy rule semantics. The compatibility module is only a
bridge while the original feature-native map rules are migrated behind this API.
"""

from collections.abc import Mapping
from typing import Any

from .feature_native_strategy_map_compatibility import (
    CONCRETE_STRATEGIES,
    IDENTITY_FIELDS,
    LegacyMapBridgeError,
    describe_legacy_map_bridge,
    evaluate_legacy_strategy_map,
)

ARTIFACT_TYPE = "signalforge_canonical_concrete_strategy_eligibility"
ARTIFACT_VERSION = "1.0.3"
CONTRACT = "canonical_concrete_strategy_eligibility"

DATA_GATE_TRUE_PATHS: tuple[str, ...] = (
    "data_quality.point_in_time_valid",
    "data_quality.option_features_sufficient",
    "data_quality.exact_option_chain_present",
    "availability.option_features_sufficient",
    "availability.exact_option_chain_present",
    "option_data.exact_option_chain_present",
)


def _get_path(mapping: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    current: Any = mapping
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _data_gate(context: Mapping[str, Any], strict: bool) -> tuple[bool, list[str]]:
    evidence: list[str] = []
    observed = False
    false_seen = False
    for path in DATA_GATE_TRUE_PATHS:
        present, value = _get_path(context, path)
        if present:
            observed = True
            evidence.append(f"{path}={bool(value)}")
            if not bool(value):
                false_seen = True
    if false_seen:
        return False, evidence
    if strict and not observed:
        return False, ["no_explicit_point_in_time_or_option_feature_data_gate"]
    return True, evidence


def _not_evaluable_item(strategy: str, reasons: list[str], gate_state: str) -> dict[str, Any]:
    return {
        "strategy": strategy,
        "eligibility_state": "not_evaluable",
        "map_score": None,
        "support_evidence": [],
        "matched_predicates": [],
        "failed_predicates": [],
        "required_granular_features": [],
        "data_gate_state": gate_state,
        "allowed_holding_period_days": [],
        "construction_requirements": {},
        "reason_codes": reasons,
        "feature_binding_lineage": [],
    }


def evaluate_concrete_strategy(
    feature_context: Mapping[str, Any],
    strategy: str,
    *,
    strict_data_gate: bool = True,
) -> dict[str, Any]:
    if not isinstance(feature_context, Mapping):
        raise TypeError("feature_context must be a Mapping")
    if strategy not in CONCRETE_STRATEGIES:
        raise ValueError(f"unsupported concrete strategy: {strategy}")

    gate_passed, gate_evidence = _data_gate(feature_context, strict_data_gate)
    if not gate_passed:
        return _not_evaluable_item(
            strategy,
            ["feature_native_data_gate_failed"] + gate_evidence,
            "failed",
        )
    try:
        return evaluate_legacy_strategy_map(feature_context, strategy)
    except LegacyMapBridgeError as exc:
        return _not_evaluable_item(
            strategy,
            ["legacy_map_semantics_not_executable_under_canonical_granular_contract", str(exc)],
            "bridge_blocked",
        )


def build_canonical_concrete_strategy_eligibility(
    feature_context: Mapping[str, Any],
    *,
    strict_data_gate: bool = True,
) -> dict[str, Any]:
    if not isinstance(feature_context, Mapping):
        raise TypeError("feature_context must be a Mapping")
    gate_passed, gate_evidence = _data_gate(feature_context, strict_data_gate)
    items = [
        evaluate_concrete_strategy(feature_context, strategy, strict_data_gate=strict_data_gate)
        for strategy in CONCRETE_STRATEGIES
    ]
    not_evaluable = [item["strategy"] for item in items if item.get("eligibility_state") == "not_evaluable"]
    bridge = describe_legacy_map_bridge()
    return {
        "adapter_type": "canonical_concrete_strategy_eligibility_engine",
        "artifact_type": ARTIFACT_TYPE,
        "artifact_version": ARTIFACT_VERSION,
        "contract": CONTRACT,
        "is_ready": gate_passed and not not_evaluable,
        "strategy_count": len(items),
        "concrete_strategy_eligibility_items": items,
        # Compatibility alias while callers migrate.
        "strategy_family_eligibility_items": items,
        "data_gate_passed": gate_passed,
        "data_gate_evidence": gate_evidence,
        "not_evaluable_strategy_count": len(not_evaluable),
        "not_evaluable_strategies": not_evaluable,
        "decision_unit": "concrete_strategy",
        "coarse_family_labels_authoritative": False,
        "identity_fields_used_as_eligibility_predicates": False,
        "summary_states_used_as_authoritative_inputs": False,
        "legacy_map_bridge": bridge,
    }


def describe_engine_contract() -> dict[str, Any]:
    bridge = describe_legacy_map_bridge()
    return {
        "artifact_type": ARTIFACT_TYPE,
        "artifact_version": ARTIFACT_VERSION,
        "contract": CONTRACT,
        "decision_unit": "concrete_strategy",
        "concrete_strategy_count": len(CONCRETE_STRATEGIES),
        "concrete_strategies": list(CONCRETE_STRATEGIES),
        "output_fields": [
            "strategy", "eligibility_state", "map_score", "support_evidence",
            "matched_predicates", "failed_predicates", "required_granular_features",
            "data_gate_state", "allowed_holding_period_days",
            "construction_requirements", "reason_codes", "feature_binding_lineage",
        ],
        "identity_context_fields": sorted(IDENTITY_FIELDS),
        "identity_fields_are_eligibility_predicates": False,
        "summary_states_are_authoritative_inputs": False,
        "missing_option_chain_policy": "not_evaluable_data_gate_failure",
        "coarse_strategy_family_layer_role": "derived_reporting_only",
        "legacy_map_bridge": bridge,
        "canonical_core_interface_ready": True,
        "granular_feature_contract_materialized": bool(bridge.get("granular_feature_contract_materialized")),
        "every_strategy_has_materialized_granular_feature_dependency": bool(bridge.get("every_strategy_has_materialized_granular_feature_dependency")),
        "required_granular_feature_count": int(bridge.get("required_granular_feature_count", 0) or 0),
        "canonical_rule_execution_ready": bool(bridge.get("executable_bridge_ready")),
    }


# Compatibility aliases for staged caller migration.
build_feature_native_strategy_family_eligibility = build_canonical_concrete_strategy_eligibility
build_signalforge_feature_native_strategy_family_eligibility = build_canonical_concrete_strategy_eligibility


__all__ = [
    "ARTIFACT_TYPE",
    "ARTIFACT_VERSION",
    "CONTRACT",
    "CONCRETE_STRATEGIES",
    "evaluate_concrete_strategy",
    "build_canonical_concrete_strategy_eligibility",
    "build_feature_native_strategy_family_eligibility",
    "build_signalforge_feature_native_strategy_family_eligibility",
    "describe_engine_contract",
]
