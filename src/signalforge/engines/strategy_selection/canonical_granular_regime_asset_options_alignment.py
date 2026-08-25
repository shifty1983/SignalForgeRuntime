from __future__ import annotations

"""Canonical granular regime/asset/options alignment materializer.

B4S v1.0.3 materializes the exact B4P concrete-strategy feature contract from
three provenance-preserving sources:

* exact leaf values already carried by the aligned regime/asset/options row;
* exact leaf values in the row's regime ``source_refs``;
* exact leaf values in the row's asset-behavior / option-behavior ``source_refs``.

Aggregate summary states are never substituted for granular feature leaves.
Missing historical values remain explicit missing values.  No strategy rule,
threshold, feature value, or availability state is inferred from a summary
state.
"""

from collections.abc import Mapping, Sequence
from typing import Any

SUMMARY_STATE_FIELDS = {
    "regime_state", "asset_behavior_state", "option_behavior_state",
    "options_behavior_state",
}

DOMAIN_SOURCE_REF_KEYS = {
    "regime": ("regime_date_map", "regime_rows", "regime"),
    "asset_behavior": ("asset_behavior_rows", "asset_rows", "asset_behavior"),
    "option_behavior": (
        "option_behavior_rows", "options_behavior_rows", "option_rows",
        "option_behavior", "options_behavior",
    ),
}

DATE_FIELDS = (
    "decision_date", "source_date", "date", "as_of_date", "quote_date",
    "regime_date", "market_date", "trade_date",
)
SYMBOL_FIELDS = (
    "symbol", "underlying_symbol", "ticker", "asset_symbol", "underlying",
)


def nested_exists(row: Mapping[str, Any], path: str) -> tuple[bool, Any]:
    cur: Any = row
    for part in path.split("."):
        if not isinstance(cur, Mapping) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def domain_leaf(required_path: str) -> tuple[str, str]:
    parts = required_path.split(".")
    if len(parts) < 3 or parts[0] != "features":
        raise ValueError(
            f"required feature is not canonical features.<domain>.<leaf>: {required_path}"
        )
    domain = parts[1]
    if domain in {"asset", "underlying_behavior"}:
        domain = "asset_behavior"
    if domain in {"options", "option_behavior", "options_behavior"}:
        domain = "option_behavior"
    return domain, ".".join(parts[2:])


def canonical_domain(domain: str) -> str:
    return "option" if domain == "option_behavior" else domain


def source_path_candidates(required_path: str, *, source_domain: str | None = None) -> list[str]:
    """Exact-leaf candidates only.

    Container names may differ between historical producer layers, but the
    required *leaf name* is never changed, aliased, or inferred.
    """
    domain, leaf = domain_leaf(required_path)
    d = source_domain or domain
    candidates = [required_path]
    if d == "regime":
        candidates += [
            f"features.regime.{leaf}", f"regime.{leaf}",
            f"regime_features.{leaf}", leaf,
        ]
    elif d == "asset_behavior":
        candidates += [
            f"features.asset_behavior.{leaf}", f"features.asset.{leaf}",
            f"asset_behavior.{leaf}", f"asset_behavior_features.{leaf}",
            f"asset_features.{leaf}", leaf,
        ]
    elif d == "option_behavior":
        candidates += [
            f"features.option.{leaf}", f"features.option_behavior.{leaf}",
            f"features.options_behavior.{leaf}", f"option.{leaf}",
            f"option_behavior.{leaf}", f"options_behavior.{leaf}",
            f"option_features.{leaf}", f"option_behavior_features.{leaf}",
            leaf,
        ]
    else:
        candidates += [f"features.{d}.{leaf}", f"{d}.{leaf}", leaf]
    return list(dict.fromkeys(candidates))


def identify_symbol(row: Mapping[str, Any]) -> str:
    for field in SYMBOL_FIELDS:
        value = row.get(field)
        if value not in (None, ""):
            return str(value).strip().upper()
    return ""


def identify_date(row: Mapping[str, Any]) -> str:
    for field in DATE_FIELDS:
        value = row.get(field)
        if value not in (None, ""):
            return str(value).strip()[:10]
    return ""


def upstream_source_ref(row: Mapping[str, Any], domain: str) -> Any:
    refs = row.get("source_refs")
    if not isinstance(refs, Mapping):
        return None
    for key in DOMAIN_SOURCE_REF_KEYS.get(domain, (domain,)):
        if key in refs:
            return refs.get(key)
    return None


def has_exact_leaf(row: Mapping[str, Any], required_path: str, domain: str) -> tuple[str, Any]:
    for path in source_path_candidates(required_path, source_domain=domain):
        exists, value = nested_exists(row, path)
        if exists:
            return path, value
    return "", None


def looks_pathish(value: str) -> bool:
    text = value.strip()
    if not text:
        return False
    low = text.lower()
    return (
        "/" in text or "\\" in text or low.endswith((".json", ".jsonl", ".csv", ".ndjson"))
        or low.startswith(("artifacts/", "data/", "src/"))
    )


def iter_source_ref_values(value: Any, *, depth: int = 0) -> list[Any]:
    """Flatten source-ref payloads without interpreting their semantics."""
    if depth > 6:
        return []
    if isinstance(value, Mapping):
        out: list[Any] = []
        # Preserve the mapping itself because some artifacts embed an upstream
        # row directly under source_refs.
        out.append(value)
        for child in value.values():
            out.extend(iter_source_ref_values(child, depth=depth + 1))
        return out
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        out: list[Any] = []
        for child in value:
            out.extend(iter_source_ref_values(child, depth=depth + 1))
        return out
    return [value]


def build_canonical_row(
    source_row: Mapping[str, Any],
    *,
    required_features: list[str],
    resolved_features: Mapping[str, Mapping[str, Any]],
    source_artifact: str,
) -> dict[str, Any]:
    symbol = identify_symbol(source_row)
    decision_date = identify_date(source_row)
    result: dict[str, Any] = {
        "artifact_type": "signalforge_canonical_granular_regime_asset_options_alignment_row",
        "schema_version": "1.0.3",
        "symbol": symbol,
        "decision_date": decision_date,
        "features": {"regime": {}, "asset_behavior": {}, "option": {}},
        "availability": {"regime": {}, "asset_behavior": {}, "option": {}},
        "lineage": {"regime": {}, "asset_behavior": {}, "option": {}},
        "source_summary_states": {
            key: source_row.get(key)
            for key in sorted(SUMMARY_STATE_FIELDS)
            if key in source_row
        },
        "source_refs": source_row.get("source_refs")
        if isinstance(source_row.get("source_refs"), Mapping)
        else {},
        "source_alignment_artifact": source_artifact,
    }
    for required in required_features:
        domain, leaf = domain_leaf(required)
        cdom = canonical_domain(domain)
        evidence = dict(resolved_features.get(required) or {})
        value = evidence.get("value") if evidence.get("value_found") else None
        present = bool(evidence.get("value_found") and value not in (None, ""))
        authoritative_availability = evidence.get("availability_state")
        availability_state = (
            str(authoritative_availability)
            if authoritative_availability not in (None, "")
            else ("available" if present else "missing")
        )
        result["features"][cdom][leaf] = value
        result["availability"][cdom][leaf] = availability_state
        result["lineage"][cdom][leaf] = {
            "required_feature": required,
            "value_present": present,
            "source_role": evidence.get("source_role", "missing"),
            "source_artifact": evidence.get("source_artifact", ""),
            "source_field_path": evidence.get("source_field_path", ""),
            "source_availability_field_path": evidence.get("source_availability_field_path", ""),
            "source_availability_state": evidence.get("availability_state", ""),
            "source_symbol": evidence.get("source_symbol", ""),
            "source_date": evidence.get("source_date", ""),
            "source_ref": evidence.get("source_ref"),
            "lookup_mode": evidence.get("lookup_mode", ""),
            "lookup_ambiguous": bool(evidence.get("lookup_ambiguous", False)),
        }
    return result


def describe_materializer_contract(
    required_features: list[str],
    source_mapping: Mapping[str, Any],
) -> dict[str, Any]:
    domains: dict[str, int] = {"regime": 0, "asset_behavior": 0, "option_behavior": 0}
    for feature in required_features:
        domain, _ = domain_leaf(feature)
        domains[domain] = domains.get(domain, 0) + 1
    return {
        "artifact_type": "signalforge_b4s_canonical_granular_alignment_materializer_contract",
        "artifact_version": "1.0.3",
        "contract": "nested_rich_option_schema_bound_canonical_granular_feature_materialization",
        "required_granular_feature_count": len(required_features),
        "required_granular_features": list(required_features),
        "required_feature_count_by_domain": domains,
        "source_mapping": dict(source_mapping),
        "source_ref_resolution_required": True,
        "summary_states_authoritative": False,
        "missing_values_synthesized": False,
        "identity_fields_are_strategy_predicates": False,
        "schema_unmapped_is_blocking": True,
        "historical_value_missing_is_blocking": False,
    }
