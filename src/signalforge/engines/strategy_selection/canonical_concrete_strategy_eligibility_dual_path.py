from __future__ import annotations

"""Canonical/legacy dual-path facade with historical alignment-source normalization.

B4Q v1.0.2 keeps the B4Q public producer contract and repairs the real historical
alignment envelope container extraction discovered by the bounded v1.0.1 canary.  Historical Stage-07 callers may pass a legacy eligibility-shaped alignment
source that is sufficient for the legacy family producer but does not itself expose the
B4P granular ``features``/``availability`` row.  The facade therefore:

1. binds the real ``alignment_source`` using the legacy producer signature;
2. recursively extracts row identities without inventing feature values;
3. prefers an already-granular row when supplied directly;
4. otherwise resolves the exact (symbol, date) row from the promoted full-calendar
   regime+asset+options alignment artifact; and
5. evaluates the canonical B4P core only on that exact row.

The promoted alignment lookup is cached once per process.  Duplicate symbol/date keys
are treated as ambiguous and are never silently selected.  No strategy thresholds or
feature values are synthesized here.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from functools import lru_cache
import inspect
import json
import os
from pathlib import Path
from typing import Any

from .canonical_concrete_strategy_eligibility import (
    CONCRETE_STRATEGIES,
    build_canonical_concrete_strategy_eligibility,
    describe_engine_contract,
)
from . import strategy_family_eligibility as _legacy_module

ARTIFACT_TYPE = "signalforge_canonical_concrete_strategy_eligibility_dual_path"
ARTIFACT_VERSION = "1.0.2"
CONTRACT = "canonical_concrete_strategy_eligibility_dual_path_caller"
NORMALIZATION_CONTRACT = "historical_alignment_source_envelope_container_normalization_v2"

_IDENTITY_FIELDS = (
    "decision_row_id", "row_id", "symbol_date_id", "symbol", "underlying",
    "underlying_symbol", "date", "decision_date", "source_date",
)
_ALLOWED_STATES = {
    "allowed", "eligible", "favored", "favourable", "supported", "approved",
    "pass", "passed", "ready", "true",
}
_BLOCKED_STATES = {
    "blocked", "not_eligible", "ineligible", "disallowed", "rejected", "false",
}
_PRIMARY_ALIGNMENT_CONTAINER_KEYS = (
    "regime_asset_options_alignment_items",
    "alignment_items",
)
_CONTAINER_KEYS = (
    *_PRIMARY_ALIGNMENT_CONTAINER_KEYS,
    "rows", "alignment_rows", "decision_rows", "items", "records",
    "alignment_source", "alignment", "alignment_row", "alignment_record",
    "regime_asset_options_alignment", "source_row", "decision_row", "row", "record",
    "payload", "data",
)
_SYMBOL_PATHS = (
    "symbol", "underlying_symbol", "ticker", "asset_symbol",
    "option_behavior.symbol", "options_behavior.symbol", "asset_behavior.symbol",
    "source_row.symbol", "decision_row.symbol", "regime_asset_options_alignment.symbol",
)
_DATE_PATHS = (
    "decision_date", "source_date", "date", "as_of_date", "trade_date",
    "option_behavior.source_date", "option_behavior.date", "options_behavior.source_date",
    "asset_behavior.source_date", "regime.source_date", "source_row.decision_date",
    "decision_row.decision_date", "regime_asset_options_alignment.source_date",
    "regime_asset_options_alignment.decision_date",
)


def _legacy_builder() -> Any:
    fn = getattr(_legacy_module, "build_signalforge_strategy_family_eligibility", None)
    if not callable(fn):
        raise RuntimeError("legacy strategy-family eligibility producer is unavailable")
    return fn


def _nested(value: Mapping[str, Any], path: str) -> Any:
    current: Any = value
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def _row_symbol(row: Mapping[str, Any]) -> str:
    for path in _SYMBOL_PATHS:
        value = _nested(row, path)
        if value not in (None, ""):
            return str(value).strip().upper()
    return ""


def _row_date(row: Mapping[str, Any]) -> str:
    for path in _DATE_PATHS:
        value = _nested(row, path)
        if value not in (None, ""):
            text = str(value).strip()
            return text[:10] if len(text) >= 10 else text
    return ""


def _row_key(row: Mapping[str, Any]) -> tuple[str, str]:
    return _row_symbol(row), _row_date(row)


def _identity(row: Mapping[str, Any]) -> dict[str, Any]:
    result = {key: row.get(key) for key in _IDENTITY_FIELDS if key in row}
    symbol, date = _row_key(row)
    if symbol and "symbol" not in result:
        result["symbol"] = symbol
    if date and not any(k in result for k in ("decision_date", "source_date", "date")):
        result["source_date"] = date
    return result


def _as_string_set(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {value}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return {str(item) for item in value}
    return {str(value)}


def _legacy_concrete_sets(item: Any) -> tuple[set[str], set[str], bool]:
    if not isinstance(item, Mapping):
        return set(), set(), False
    concrete = set(CONCRETE_STRATEGIES)
    allowed: set[str] = set()
    blocked: set[str] = set()
    for key in ("allowed_strategy_families", "favored_strategy_families", "eligible_strategies", "allowed_strategies"):
        allowed |= (_as_string_set(item.get(key)) & concrete)
    for key in ("blocked_strategy_families", "discouraged_strategy_families", "blocked_strategies", "ineligible_strategies"):
        blocked |= (_as_string_set(item.get(key)) & concrete)
    strategy = item.get("strategy") or item.get("strategy_id") or item.get("strategy_family")
    state = str(item.get("eligibility_state") or item.get("status") or "").strip().lower()
    if strategy in concrete:
        if state in _ALLOWED_STATES:
            allowed.add(str(strategy))
        elif state in _BLOCKED_STATES:
            blocked.add(str(strategy))
    return allowed, blocked, bool(allowed or blocked)


def _canonical_concrete_sets(result: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    allowed: set[str] = set()
    blocked: set[str] = set()
    for item in result.get("concrete_strategy_eligibility_items", []) or []:
        if not isinstance(item, Mapping):
            continue
        strategy = str(item.get("strategy") or "")
        state = str(item.get("eligibility_state") or "").strip().lower()
        if state in _ALLOWED_STATES:
            allowed.add(strategy)
        elif state in _BLOCKED_STATES:
            blocked.add(strategy)
    return allowed, blocked


def _feature_present(row: Mapping[str, Any], path: str) -> bool:
    current: Any = row
    for part in str(path).split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False
        current = current[part]
    return True


def _required_features() -> tuple[str, ...]:
    contract = describe_engine_contract()
    return tuple(str(x) for x in (contract.get("required_granular_features") or []))


def _granular_presence_count(row: Mapping[str, Any]) -> int:
    return sum(1 for feature in _required_features() if _feature_present(row, feature))


def _bind_alignment_source(args: tuple[Any, ...], kwargs: Mapping[str, Any]) -> tuple[Any, dict[str, Any]]:
    builder = _legacy_builder()
    diagnostics: dict[str, Any] = {
        "binding_method": "",
        "legacy_signature": str(inspect.signature(builder)),
        "argument_count": len(args),
        "keyword_names": sorted(str(k) for k in kwargs),
    }
    try:
        bound = inspect.signature(builder).bind_partial(*args, **dict(kwargs))
        if "alignment_source" in bound.arguments:
            diagnostics["binding_method"] = "legacy_signature_bind_alignment_source"
            return bound.arguments.get("alignment_source"), diagnostics
    except Exception as exc:
        diagnostics["signature_bind_error"] = f"{type(exc).__name__}: {exc}"
    if "alignment_source" in kwargs:
        diagnostics["binding_method"] = "keyword_alignment_source_fallback"
        return kwargs.get("alignment_source"), diagnostics
    if args:
        diagnostics["binding_method"] = "first_positional_fallback"
        return args[0], diagnostics
    diagnostics["binding_method"] = "unresolved"
    return None, diagnostics


def _looks_row_like(value: Mapping[str, Any]) -> bool:
    if _row_symbol(value) and _row_date(value):
        return True
    if isinstance(value.get("features"), Mapping) or isinstance(value.get("availability"), Mapping):
        return True
    return False


def _candidate_content_fingerprint(row: Mapping[str, Any]) -> str:
    try:
        return json.dumps(row, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))
    except Exception:
        return repr(sorted((str(k), repr(v)) for k, v in row.items()))


def _extract_candidate_rows(source: Any, *, max_depth: int = 6) -> list[Mapping[str, Any]]:
    """Extract real alignment rows from the legacy artifact envelope.

    The historical caller passes the output of the alignment builder, whose real
    row containers are ``regime_asset_options_alignment_items`` and
    ``alignment_items``.  Both may expose the same logical row, so exact
    duplicate mappings are collapsed.  Conflicting mappings sharing the same
    symbol/date are deliberately preserved; downstream 1:1 canary checks then
    fail closed instead of silently selecting one.
    """
    rows: list[Mapping[str, Any]] = []
    seen_objects: set[int] = set()

    def visit(value: Any, depth: int) -> None:
        if value is None or depth > max_depth:
            return
        object_id = id(value)
        if object_id in seen_objects:
            return
        if isinstance(value, Mapping):
            seen_objects.add(object_id)
            if _looks_row_like(value):
                rows.append(value)
            # Visit the real historical alignment containers first.
            for key in _PRIMARY_ALIGNMENT_CONTAINER_KEYS:
                if key in value:
                    visit(value.get(key), depth + 1)
            for key in _CONTAINER_KEYS:
                if key in _PRIMARY_ALIGNMENT_CONTAINER_KEYS:
                    continue
                if key in value:
                    visit(value.get(key), depth + 1)
            return
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            seen_objects.add(object_id)
            for item in value:
                visit(item, depth + 1)

    visit(source, 0)
    deduped: list[Mapping[str, Any]] = []
    seen_exact: set[tuple[str, str, str]] = set()
    for row in rows:
        symbol, date = _row_key(row)
        fingerprint = _candidate_content_fingerprint(row)
        key = (symbol, date, fingerprint)
        if key in seen_exact:
            continue
        seen_exact.add(key)
        deduped.append(row)
    return deduped

def _repo_root() -> Path | None:
    explicit = os.environ.get("SIGNALFORGE_REPOSITORY_ROOT")
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if (path / "src" / "signalforge").exists():
            return path
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "src" / "signalforge").exists():
            return parent
    cwd = Path.cwd().resolve()
    for parent in [cwd, *cwd.parents]:
        if (parent / "src" / "signalforge").exists():
            return parent
    return None


def _promoted_alignment_path() -> Path | None:
    explicit = os.environ.get("SIGNALFORGE_CANONICAL_ALIGNMENT_ROWS")
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if path.is_file():
            return path
    repo = _repo_root()
    if repo is None:
        return None
    candidates: list[Path] = []
    artifacts = repo / "artifacts"
    if artifacts.exists():
        for root in artifacts.glob("promoted_full_calendar_regime_asset_options_alignment_v103_*"):
            path = root / "signalforge_full_daily_historical_regime_asset_options_alignment_rows.jsonl"
            if path.is_file():
                candidates.append(path)
        for root in artifacts.glob("promoted_full_calendar_regime_asset_options_alignment_*"):
            path = root / "signalforge_full_daily_historical_regime_asset_options_alignment_rows.jsonl"
            if path.is_file():
                candidates.append(path)
    canonical = repo / "data" / "canonical" / "signalforge_pipeline"
    if canonical.exists():
        candidates.extend(canonical.glob("**/*regime*asset*option*alignment*rows.jsonl"))
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime_ns)


@lru_cache(maxsize=1)
def _alignment_index() -> tuple[dict[tuple[str, str], dict[str, Any]], set[tuple[str, str]], dict[str, Any]]:
    path = _promoted_alignment_path()
    if path is None:
        return {}, set(), {"path": "", "row_count": 0, "unique_key_count": 0, "ambiguous_key_count": 0}
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    row_count = 0
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            value = json.loads(text)
            if not isinstance(value, Mapping):
                continue
            row = dict(value)
            key = _row_key(row)
            if all(key):
                buckets[key].append(row)
            row_count += 1
    ambiguous = {key for key, values in buckets.items() if len(values) != 1}
    index = {key: values[0] for key, values in buckets.items() if len(values) == 1}
    return index, ambiguous, {
        "path": str(path),
        "row_count": row_count,
        "unique_key_count": len(index),
        "ambiguous_key_count": len(ambiguous),
    }


def clear_alignment_normalization_cache() -> None:
    _alignment_index.cache_clear()


def _resolve_canonical_rows(source: Any) -> tuple[list[Mapping[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    candidates = _extract_candidate_rows(source)
    index: dict[tuple[str, str], dict[str, Any]] | None = None
    ambiguous: set[tuple[str, str]] = set()
    index_meta: dict[str, Any] = {}
    resolved: list[Mapping[str, Any]] = []
    resolved_diagnostics: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    for candidate in candidates:
        key = _row_key(candidate)
        direct_count = _granular_presence_count(candidate)
        record = {
            "symbol": key[0],
            "date": key[1],
            "candidate_top_level_keys": sorted(str(k) for k in candidate.keys())[:80],
            "candidate_granular_feature_presence_count": direct_count,
            "normalization_mode": "",
            "canonical_granular_feature_presence_count": 0,
            "lookup_ambiguous": False,
        }
        if direct_count > 0:
            resolved_row = candidate
            record["normalization_mode"] = "direct_granular_alignment_row"
        elif all(key):
            if index is None:
                index, ambiguous, index_meta = _alignment_index()
            if key in ambiguous:
                record["normalization_mode"] = "exact_identity_lookup_ambiguous"
                record["lookup_ambiguous"] = True
                diagnostics.append(record)
                continue
            resolved_row = index.get(key)
            if resolved_row is None:
                record["normalization_mode"] = "exact_identity_lookup_miss"
                diagnostics.append(record)
                continue
            record["normalization_mode"] = "exact_identity_promoted_alignment_lookup"
        else:
            record["normalization_mode"] = "identity_unavailable"
            diagnostics.append(record)
            continue
        record["canonical_granular_feature_presence_count"] = _granular_presence_count(resolved_row)
        resolved.append(resolved_row)
        resolved_diagnostics.append(record)
        diagnostics.append(record)
    if index is None:
        _, _, index_meta = _alignment_index()
    return resolved, resolved_diagnostics, {**index_meta, "all_candidate_diagnostics": diagnostics[:50]}


def _parity_summary(input_rows: list[Mapping[str, Any]], legacy_items: list[Any], canonical_rows: list[dict[str, Any]]) -> dict[str, Any]:
    comparable = 0
    matches = 0
    mismatches = 0
    details: list[dict[str, Any]] = []
    paired = min(len(input_rows), len(legacy_items), len(canonical_rows))
    for index in range(paired):
        legacy_allowed, legacy_blocked, is_comparable = _legacy_concrete_sets(legacy_items[index])
        canonical_allowed, canonical_blocked = _canonical_concrete_sets(canonical_rows[index]["canonical_result"])
        if is_comparable:
            comparable += 1
            same = legacy_allowed == canonical_allowed and legacy_blocked == canonical_blocked
            matches += int(same)
            mismatches += int(not same)
            if not same and len(details) < 100:
                details.append({
                    "index": index,
                    "identity": _identity(input_rows[index]),
                    "legacy_allowed": sorted(legacy_allowed),
                    "legacy_blocked": sorted(legacy_blocked),
                    "canonical_allowed": sorted(canonical_allowed),
                    "canonical_blocked": sorted(canonical_blocked),
                })
    if mismatches:
        state = "concrete_state_mismatch"
    elif comparable and matches == comparable:
        state = "concrete_state_exact_on_comparable_rows"
    else:
        state = "structural_only_no_direct_concrete_legacy_comparison"
    return {
        "parity_state": state,
        "input_row_count": len(input_rows),
        "legacy_item_count": len(legacy_items),
        "canonical_row_count": len(canonical_rows),
        "paired_row_count": paired,
        "legacy_concrete_comparable_row_count": comparable,
        "concrete_state_match_row_count": matches,
        "concrete_state_mismatch_row_count": mismatches,
        "noncomparable_row_count": max(0, paired - comparable),
        "population_count_parity": len(input_rows) == len(canonical_rows),
        "mismatch_samples": details,
    }


def build_signalforge_strategy_family_eligibility(*args: Any, **kwargs: Any) -> dict[str, Any]:
    legacy_raw = _legacy_builder()(*args, **kwargs)
    legacy_result = dict(legacy_raw) if isinstance(legacy_raw, Mapping) else {"legacy_result": legacy_raw}
    source, binding_diag = _bind_alignment_source(args, kwargs)
    canonical_input_rows, normalization_rows, index_meta = _resolve_canonical_rows(source)

    canonical_rows: list[dict[str, Any]] = []
    canonical_not_evaluable_rows = 0
    canonical_data_gate_failed_rows = 0
    for row_index, row in enumerate(canonical_input_rows):
        result = build_canonical_concrete_strategy_eligibility(row, strict_data_gate=True)
        if int(result.get("not_evaluable_strategy_count", 0) or 0):
            canonical_not_evaluable_rows += 1
        if not bool(result.get("data_gate_passed")):
            canonical_data_gate_failed_rows += 1
        present_required = [feature for feature in _required_features() if _feature_present(row, feature)]
        canonical_rows.append({
            **_identity(row),
            "canonical_result": result,
            "alignment_normalization": normalization_rows[row_index] if row_index < len(normalization_rows) else {},
            "canonical_input_present_required_features": present_required,
            "canonical_input_present_required_feature_count": len(present_required),
        })

    legacy_items_raw = legacy_result.get("strategy_family_eligibility_items", [])
    legacy_items = list(legacy_items_raw) if isinstance(legacy_items_raw, Sequence) and not isinstance(legacy_items_raw, (str, bytes, bytearray)) else []
    parity = _parity_summary(canonical_input_rows, legacy_items, canonical_rows)
    contract = describe_engine_contract()

    if len(legacy_items) == len(canonical_rows):
        augmented_items: list[Any] = []
        for index, legacy_item in enumerate(legacy_items):
            if isinstance(legacy_item, Mapping):
                augmented = dict(legacy_item)
                canonical_result = canonical_rows[index]["canonical_result"]
                augmented["canonical_concrete_strategy_eligibility_items"] = canonical_result.get("concrete_strategy_eligibility_items", [])
                augmented["canonical_concrete_strategy_data_gate_passed"] = canonical_result.get("data_gate_passed")
                augmented["canonical_concrete_strategy_not_evaluable_strategy_count"] = canonical_result.get("not_evaluable_strategy_count")
                augmented["canonical_concrete_strategy_eligibility_version"] = canonical_result.get("artifact_version")
                augmented["canonical_alignment_normalization"] = canonical_rows[index].get("alignment_normalization", {})
                augmented_items.append(augmented)
            else:
                augmented_items.append(legacy_item)
        legacy_result["strategy_family_eligibility_items"] = augmented_items

    normalization_counts = Counter(str(r.get("normalization_mode") or "") for r in normalization_rows)
    legacy_result["canonical_concrete_strategy_eligibility_shadow_rows"] = canonical_rows
    legacy_result["canonical_concrete_strategy_eligibility_shadow_summary"] = {
        "artifact_type": ARTIFACT_TYPE,
        "artifact_version": ARTIFACT_VERSION,
        "contract": CONTRACT,
        "normalization_contract": NORMALIZATION_CONTRACT,
        "alignment_source_binding": binding_diag,
        "alignment_candidate_row_count": len(normalization_rows),
        "canonical_input_row_count": len(canonical_input_rows),
        "canonical_row_count": len(canonical_rows),
        "canonical_strategy_item_count": sum(len(r["canonical_result"].get("concrete_strategy_eligibility_items", []) or []) for r in canonical_rows),
        "canonical_not_evaluable_row_count": canonical_not_evaluable_rows,
        "canonical_data_gate_failed_row_count": canonical_data_gate_failed_rows,
        "canonical_required_granular_feature_count": int(contract.get("required_granular_feature_count", 0) or 0),
        "normalization_mode_counts": dict(normalization_counts),
        "promoted_alignment_lookup": index_meta,
        "normalization_diagnostics": normalization_rows[:20],
        "legacy_envelope_preserved": True,
        "canonical_path_role": "authoritative_candidate_under_dual_path_parity",
        "legacy_path_role": "compatibility_shadow_until_parity_promotion",
    }
    legacy_result["canonical_concrete_strategy_dual_path_parity"] = parity
    legacy_result["canonical_concrete_strategy_caller_migration_active"] = True
    return legacy_result


build_feature_native_strategy_family_eligibility = build_signalforge_strategy_family_eligibility
build_signalforge_feature_native_strategy_family_eligibility = build_signalforge_strategy_family_eligibility


def describe_dual_path_contract() -> dict[str, Any]:
    core = describe_engine_contract()
    _, _, lookup = _alignment_index()
    return {
        "artifact_type": ARTIFACT_TYPE,
        "artifact_version": ARTIFACT_VERSION,
        "contract": CONTRACT,
        "normalization_contract": NORMALIZATION_CONTRACT,
        "public_producer_symbol": "build_signalforge_strategy_family_eligibility",
        "canonical_core_callable": "build_canonical_concrete_strategy_eligibility",
        "canonical_decision_unit": "concrete_strategy",
        "concrete_strategy_count": len(CONCRETE_STRATEGIES),
        "required_granular_feature_count": int(core.get("required_granular_feature_count", 0) or 0),
        "required_granular_features": list(core.get("required_granular_features") or []),
        "legacy_envelope_preserved": True,
        "historical_alignment_exact_identity_lookup_enabled": True,
        "historical_alignment_envelope_container_keys": list(_PRIMARY_ALIGNMENT_CONTAINER_KEYS),
        "exact_duplicate_alignment_rows_collapsed": True,
        "conflicting_same_identity_rows_fail_closed_via_population_parity": True,
        "promoted_alignment_lookup": lookup,
        "legacy_path_role": "compatibility_shadow_until_parity_promotion",
        "canonical_path_role": "authoritative_candidate_under_dual_path_parity",
        "full_calendar_execution_performed_by_facade_definition": False,
    }


def __getattr__(name: str) -> Any:
    return getattr(_legacy_module, name)


__all__ = [
    "ARTIFACT_TYPE", "ARTIFACT_VERSION", "CONTRACT", "NORMALIZATION_CONTRACT",
    "build_signalforge_strategy_family_eligibility",
    "build_feature_native_strategy_family_eligibility",
    "build_signalforge_feature_native_strategy_family_eligibility",
    "clear_alignment_normalization_cache",
    "describe_dual_path_contract",
]
