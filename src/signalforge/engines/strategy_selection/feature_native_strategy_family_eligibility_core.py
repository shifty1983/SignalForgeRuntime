from __future__ import annotations

"""Canonical feature-native strategy-family eligibility core.

This module deliberately establishes a new architecture boundary:

    granular feature context -> feature_native_strategy_maps -> eligibility items

Backtesting and runtime callers may adapt rows into this contract, but they must
not own independent strategy-family eligibility rules.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import importlib
import inspect
import json
import math
import re
from typing import Any, Callable

ARTIFACT_TYPE = "signalforge_feature_native_strategy_family_eligibility"
ARTIFACT_VERSION = "1.0.0"
MAP_MODULE = "signalforge.engines.strategy_selection.feature_native_strategy_maps"

STRATEGY_FAMILIES: tuple[str, ...] = (
    "long_call",
    "long_put",
    "bull_call_debit_spread",
    "bear_put_debit_spread",
    "put_credit_spread",
    "call_credit_spread",
    "iron_condor",
    "iron_butterfly",
    "calendar_spread",
    "diagonal_spread",
)

IDENTITY_OR_JOIN_FIELDS = {
    "symbol", "underlying", "underlying_symbol", "date", "decision_date",
    "source_date", "sequence", "row_id", "trade_key", "strategy",
    "strategy_family", "strategy_id", "contract_id", "leg_selection_id",
}

SUMMARY_STATE_FIELDS = {
    "regime", "regime_state", "asset_behavior", "asset_behavior_state",
    "option_behavior", "option_behavior_state",
}

WHOLE_CONTEXT_PARAMETER_NAMES = {
    "alignment_source", "alignment_row", "row", "record", "context",
    "feature_context", "features", "feature_map", "feature_row",
}

DATA_GATE_TRUE_PATHS = (
    "data_quality.exact_option_chain_present",
    "availability.exact_option_chain_present",
    "option_data.exact_option_chain_present",
    "data_quality.option_features_sufficient",
    "availability.option_features_sufficient",
)


class FeatureNativeEligibilityContractError(RuntimeError):
    pass


@dataclass(frozen=True)
class FamilyTarget:
    family: str
    callable_name: str
    callable_object: Callable[..., Any]
    source: str
    score: int


def _normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _load_map_module():
    return importlib.import_module(MAP_MODULE)


def _candidate_mapping_containers(module: Any) -> list[tuple[str, Mapping[str, Any]]]:
    rows: list[tuple[str, Mapping[str, Any]]] = []
    for name, value in vars(module).items():
        if name.startswith("__") or not isinstance(value, Mapping):
            continue
        keys = {str(k) for k in value.keys()}
        if set(STRATEGY_FAMILIES).issubset(keys):
            rows.append((name, value))
    return rows


def _callable_score(family: str, name: str, fn: Callable[..., Any]) -> int:
    f = _normalize_name(family)
    n = _normalize_name(name)
    if n == f:
        return 1000
    exact_forms = {
        f"build{f}", f"evaluate{f}", f"score{f}", f"map{f}", f"{f}map",
        f"{f}score", f"{f}eligibility", f"evaluate{f}map", f"build{f}map",
    }
    if n in exact_forms:
        return 950
    score = 0
    if f in n:
        score += 600
    if any(token in n for token in ("map", "score", "evaluate", "eligib", "strategy")):
        score += 200
    try:
        source = inspect.getsource(fn)
    except Exception:
        source = ""
    if family in source:
        score += 100
    return score


def resolve_family_targets(module: Any | None = None) -> dict[str, FamilyTarget]:
    module = module or _load_map_module()
    resolved: dict[str, FamilyTarget] = {}

    # Highest authority: an explicit mapping containing every concrete family.
    for container_name, container in _candidate_mapping_containers(module):
        for family in STRATEGY_FAMILIES:
            value = container.get(family)
            if callable(value):
                target = FamilyTarget(family, getattr(value, "__name__", family), value, f"mapping:{container_name}", 2000)
                existing = resolved.get(family)
                if existing is None or target.score > existing.score:
                    resolved[family] = target

    # Fallback: directly named family callables in the authoritative map module.
    callables = [(name, value) for name, value in vars(module).items() if callable(value) and getattr(value, "__module__", None) == module.__name__]
    for family in STRATEGY_FAMILIES:
        candidates: list[FamilyTarget] = []
        for name, fn in callables:
            score = _callable_score(family, name, fn)
            if score >= 600:
                candidates.append(FamilyTarget(family, name, fn, "module_callable", score))
        if candidates:
            candidates.sort(key=lambda row: (-row.score, row.callable_name))
            top = candidates[0]
            tied = [row for row in candidates if row.score == top.score]
            if len(tied) == 1:
                existing = resolved.get(family)
                if existing is None or top.score > existing.score:
                    resolved[family] = top

    return resolved


def describe_map_contract(module: Any | None = None) -> dict[str, Any]:
    module = module or _load_map_module()
    targets = resolve_family_targets(module)
    rows: list[dict[str, Any]] = []
    missing_families: list[str] = []
    identity_parameter_families: list[str] = []
    summary_parameter_families: list[str] = []
    feature_parameters: set[str] = set()

    for family in STRATEGY_FAMILIES:
        target = targets.get(family)
        if target is None:
            missing_families.append(family)
            continue
        signature = inspect.signature(target.callable_object)
        required: list[str] = []
        optional: list[str] = []
        identity: list[str] = []
        summary: list[str] = []
        whole_context: list[str] = []
        local_feature_parameters: list[str] = []
        for name, parameter in signature.parameters.items():
            if name in {"self", "cls"} or parameter.kind in {inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}:
                continue
            if name in WHOLE_CONTEXT_PARAMETER_NAMES:
                whole_context.append(name)
            elif name in IDENTITY_OR_JOIN_FIELDS:
                identity.append(name)
            elif name in SUMMARY_STATE_FIELDS:
                summary.append(name)
            else:
                feature_parameters.add(name)
                local_feature_parameters.append(name)
            if parameter.default is inspect._empty:
                required.append(name)
            else:
                optional.append(name)
        if identity:
            identity_parameter_families.append(family)
        if summary and not local_feature_parameters and not whole_context:
            summary_parameter_families.append(family)
        rows.append({
            "strategy_family": family,
            "callable_name": target.callable_name,
            "resolution_source": target.source,
            "resolution_score": target.score,
            "signature": str(signature),
            "required_parameters": required,
            "optional_parameters": optional,
            "whole_context_parameters": whole_context,
            "identity_or_join_parameters": identity,
            "summary_state_parameters": summary,
            "non_identity_feature_parameters": [
                name for name in list(required) + list(optional)
                if name not in WHOLE_CONTEXT_PARAMETER_NAMES
                and name not in IDENTITY_OR_JOIN_FIELDS
                and name not in SUMMARY_STATE_FIELDS
            ],
        })

    return {
        "map_module": MAP_MODULE,
        "map_module_file": getattr(module, "__file__", None),
        "strategy_family_count": len(STRATEGY_FAMILIES),
        "resolved_strategy_family_count": len(targets),
        "missing_strategy_families": missing_families,
        "identity_parameter_families": sorted(set(identity_parameter_families)),
        "summary_only_parameter_families": sorted(set(summary_parameter_families)),
        "feature_parameter_count": len(feature_parameters),
        "feature_parameters": sorted(feature_parameters),
        "family_contract_rows": rows,
    }


def _get_path(mapping: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    current: Any = mapping
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _flatten(mapping: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, list[str]]]:
    exact: dict[str, Any] = {}
    leaf_paths: dict[str, list[str]] = {}

    def visit(value: Any, prefix: str) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                key = str(key)
                path = f"{prefix}.{key}" if prefix else key
                visit(child, path)
            return
        exact[prefix] = value
        leaf = prefix.split(".")[-1]
        leaf_paths.setdefault(leaf, []).append(prefix)

    visit(mapping, "")
    return exact, leaf_paths


def _data_gate(context: Mapping[str, Any], strict: bool) -> tuple[bool, list[str]]:
    evidence: list[str] = []
    observed = False
    any_false = False
    for path in DATA_GATE_TRUE_PATHS:
        present, value = _get_path(context, path)
        if present:
            observed = True
            evidence.append(f"{path}={bool(value)}")
            if not bool(value):
                any_false = True
    present, value = _get_path(context, "data_quality.point_in_time_valid")
    if present:
        observed = True
        evidence.append(f"data_quality.point_in_time_valid={bool(value)}")
        if not bool(value):
            any_false = True
    if any_false:
        return False, evidence
    if strict and not observed:
        return False, ["no_explicit_option_data_or_point_in_time_gate"]
    return True, evidence


def _bind_callable(target: FamilyTarget, context: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    signature = inspect.signature(target.callable_object)
    exact, leaf_paths = _flatten(context)
    kwargs: dict[str, Any] = {}
    missing: list[str] = []
    for name, parameter in signature.parameters.items():
        if name in {"self", "cls"} or parameter.kind in {inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}:
            continue
        if name in WHOLE_CONTEXT_PARAMETER_NAMES:
            kwargs[name] = context
            continue
        if name in IDENTITY_OR_JOIN_FIELDS:
            raise FeatureNativeEligibilityContractError(
                f"strategy family {target.family} map callable {target.callable_name} requires identity/join parameter {name}; "
                "identity fields are prohibited as eligibility predicates"
            )
        if name in exact:
            kwargs[name] = exact[name]
            continue
        paths = leaf_paths.get(name, [])
        if len(paths) == 1:
            kwargs[name] = exact[paths[0]]
            continue
        # Also allow fully-qualified parameter names encoded with double underscore.
        dotted = name.replace("__", ".")
        if dotted in exact:
            kwargs[name] = exact[dotted]
            continue
        if parameter.default is inspect._empty:
            missing.append(name)
    return kwargs, missing


def _normalize_family_result(family: str, raw: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "strategy_family": family,
        "status": "review_required",
        "score": None,
        "hard_block": False,
        "reasons": [],
        "raw_result": raw,
    }
    if isinstance(raw, Mapping):
        for key in ("status", "strategy_family_status", "eligibility", "eligibility_status", "family_status"):
            value = raw.get(key)
            if value is not None:
                item["status"] = str(value)
                break
        for key in ("score", "strategy_score", "map_score", "eligibility_score"):
            value = raw.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
                item["score"] = float(value)
                break
        for key in ("hard_block", "blocked", "is_blocked"):
            if key in raw:
                item["hard_block"] = bool(raw.get(key))
                break
        reasons = raw.get("reasons", raw.get("reason_codes", raw.get("reason")))
        if isinstance(reasons, str):
            item["reasons"] = [reasons]
        elif isinstance(reasons, Sequence) and not isinstance(reasons, (str, bytes, bytearray)):
            item["reasons"] = [str(x) for x in reasons]
    elif isinstance(raw, bool):
        item["status"] = "allowed" if raw else "blocked"
        item["hard_block"] = not raw
    elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
        item["score"] = float(raw)
        item["status"] = "allowed"
    elif isinstance(raw, str):
        item["status"] = raw
    return item


def build_feature_native_strategy_family_eligibility(
    feature_context: Mapping[str, Any],
    *,
    strict_data_gate: bool = True,
) -> dict[str, Any]:
    if not isinstance(feature_context, Mapping):
        raise TypeError("feature_context must be a Mapping")

    gate_passed, gate_evidence = _data_gate(feature_context, strict_data_gate)
    targets = resolve_family_targets()
    unresolved = [family for family in STRATEGY_FAMILIES if family not in targets]
    if unresolved:
        raise FeatureNativeEligibilityContractError(
            "authoritative feature-native strategy map module does not resolve callable targets for: " + ", ".join(unresolved)
        )

    items: list[dict[str, Any]] = []
    missing_features: dict[str, list[str]] = {}
    if not gate_passed:
        for family in STRATEGY_FAMILIES:
            items.append({
                "strategy_family": family,
                "status": "not_evaluable",
                "score": None,
                "hard_block": True,
                "reasons": ["feature_native_data_gate_failed"] + gate_evidence,
                "raw_result": None,
            })
    else:
        for family in STRATEGY_FAMILIES:
            target = targets[family]
            kwargs, missing = _bind_callable(target, feature_context)
            if missing:
                missing_features[family] = missing
                items.append({
                    "strategy_family": family,
                    "status": "not_evaluable",
                    "score": None,
                    "hard_block": True,
                    "reasons": ["missing_required_granular_features"] + missing,
                    "raw_result": None,
                })
                continue
            raw = target.callable_object(**kwargs)
            item = _normalize_family_result(family, raw)
            item["map_callable"] = target.callable_name
            item["map_resolution_source"] = target.source
            items.append(item)

    return {
        "adapter_type": "feature_native_strategy_family_eligibility_core",
        "artifact_type": ARTIFACT_TYPE,
        "artifact_version": ARTIFACT_VERSION,
        "is_ready": gate_passed and not missing_features and all(item["status"] != "not_evaluable" for item in items),
        "strategy_family_eligibility_items": items,
        "strategy_family_count": len(items),
        "data_gate_passed": gate_passed,
        "data_gate_evidence": gate_evidence,
        "missing_required_features_by_family": missing_features,
        "summary_states_used_as_authoritative_inputs": False,
        "identity_fields_used_as_eligibility_predicates": False,
    }


# Deliberate compatibility alias for future caller migration.
build_signalforge_feature_native_strategy_family_eligibility = build_feature_native_strategy_family_eligibility


__all__ = [
    "ARTIFACT_TYPE",
    "ARTIFACT_VERSION",
    "STRATEGY_FAMILIES",
    "FeatureNativeEligibilityContractError",
    "describe_map_contract",
    "resolve_family_targets",
    "build_feature_native_strategy_family_eligibility",
    "build_signalforge_feature_native_strategy_family_eligibility",
]
