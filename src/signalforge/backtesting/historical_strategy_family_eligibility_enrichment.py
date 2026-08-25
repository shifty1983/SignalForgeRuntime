from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping

from signalforge.engines.alignment.regime_asset_options_alignment import (
    build_signalforge_regime_asset_options_alignment,
)
from signalforge.engines.strategy_selection.canonical_concrete_strategy_eligibility_dual_path import (
    build_signalforge_strategy_family_eligibility,
)
from signalforge.engines.options_behavior.option_behavior_state import (
    normalize_option_behavior_policy_item as _core_normalize_option_behavior_policy_item,
    parse_coarse_option_state as _core_parse_coarse_option_state,
    policy_options_behavior_state as _core_policy_options_behavior_state,
    premium_bias_from_option_state as _core_premium_bias_from_option_state,
)


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at line {line_number}: {exc}") from exc
            if not isinstance(payload, dict):
                raise ValueError(f"Expected JSON object at line {line_number}.")
            rows.append(payload)
    return rows


def write_jsonl(path: str | Path, rows: Iterable[Mapping[str, Any]]) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, separators=(",", ":"), default=str))
            handle.write("\n")


def write_json(path: str | Path, payload: Mapping[str, Any]) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def _as_mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _clean_text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _symbol(row: Mapping[str, Any]) -> str:
    return _clean_text(row.get("symbol")).upper()


def _source_date(item: Mapping[str, Any], row: Mapping[str, Any]) -> str | None:
    for key in ("source_date", "decision_date", "as_of_date", "date"):
        value = item.get(key) or row.get(key)
        if value:
            return _clean_text(value)
    return None


def _with_common_aliases(
    item: Mapping[str, Any],
    *,
    row: Mapping[str, Any],
    symbol: str,
    state_aliases: tuple[str, ...],
) -> dict[str, Any]:
    out = dict(item)
    out.setdefault("symbol", symbol)

    state = out.get("state")
    if state is not None:
        for alias in state_aliases:
            out.setdefault(alias, state)

    source_date = _source_date(out, row)
    if source_date:
        out.setdefault("source_date", source_date)
        out.setdefault("as_of_date", source_date)
        out.setdefault("date", source_date)

    return out


def _single_row_sources(row: Mapping[str, Any], *, options_behavior_lookup: Mapping[tuple[str, str], Mapping[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    symbol = _symbol(row)

    regime = _with_common_aliases(
        _as_mapping(row.get("regime")),
        row=row,
        symbol=symbol,
        state_aliases=("regime_state", "macro_regime", "market_regime"),
    )

    asset_behavior = _with_common_aliases(
        _as_mapping(row.get("asset_behavior")),
        row=row,
        symbol=symbol,
        state_aliases=("asset_behavior_state", "behavior_state"),
    )

    base_option_behavior = _with_common_aliases(
        _as_mapping(row.get("option_behavior")),
        row=row,
        symbol=symbol,
        state_aliases=("option_behavior_state", "options_behavior_state", "behavior_state"),
    )

    option_behavior_override = _lookup_options_behavior_override(
        options_behavior_lookup,
        row=row,
        symbol=symbol,
    )

    option_behavior = _enriched_options_item(
        _merge_options_behavior_items(base_option_behavior, option_behavior_override),
        row=row,
        symbol=symbol,
    )

    regime_source = {
        "artifact_type": "historical_decision_row_regime_source",
        "is_ready": True,
        "symbol": symbol,
        "regime": regime,
        "market_regime": regime,
        "macro_regime": regime.get("macro_regime") or regime.get("regime_state") or regime.get("state"),
        "regime_state": regime.get("regime_state") or regime.get("state"),
        "source_date": regime.get("source_date"),
        "as_of_date": regime.get("as_of_date"),
        "regime_rows": [regime],
        "weekly_regime_rows": [regime],
        "historical_regime_rows": [regime],
        "items": [regime],
    }

    asset_behavior_source = {
        "artifact_type": "historical_decision_row_asset_behavior_source",
        "is_ready": True,
        "symbol": symbol,
        "asset_behavior": asset_behavior,
        "asset_behavior_state": asset_behavior.get("asset_behavior_state") or asset_behavior.get("state"),
        "asset_behavior_rows": [asset_behavior],
        "asset_behavior_items": [asset_behavior],
        "historical_asset_behavior_rows": [asset_behavior],
        "decision_rows": [asset_behavior],
        "items": [asset_behavior],
    }

    options_behavior_source = {
        "artifact_type": "historical_decision_row_options_behavior_source",
        "is_ready": True,
        "symbol": symbol,
        "option_behavior": option_behavior,
        "options_behavior": option_behavior,
        "option_behavior_state": option_behavior.get("option_behavior_state") or option_behavior.get("state"),
        "options_behavior_state": option_behavior.get("options_behavior_state") or option_behavior.get("state"),
        "option_behavior_rows": [option_behavior],
        "options_behavior_rows": [option_behavior],
        "option_behavior_items": [option_behavior],
        "options_behavior_items": [option_behavior],
        "historical_option_behavior_rows": [option_behavior],
        "decision_rows": [option_behavior],
        "items": [option_behavior],
    }

    return regime_source, asset_behavior_source, options_behavior_source


def _first_mapping(payload: Mapping[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, Mapping):
                    return dict(item)
        elif isinstance(value, Mapping):
            return dict(value)
    return {}


def _as_string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        return [_clean_text(item) for item in value if _clean_text(item)]
    if isinstance(value, tuple):
        return [_clean_text(item) for item in value if _clean_text(item)]
    if isinstance(value, set):
        return sorted(_clean_text(item) for item in value if _clean_text(item))
    return []


def _load_json_or_jsonl_records(path: Path) -> list[dict[str, Any]]:
    if not path:
        return []

    if path.suffix.lower() == ".jsonl":
        return read_jsonl(path)

    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    if isinstance(payload, list):
        return [dict(item) for item in payload if isinstance(item, Mapping)]

    if isinstance(payload, Mapping):
        for key in (
            "options_behavior_integration_items",
            "option_behavior_integration_items",
            "options_behavior_rows",
            "option_behavior_rows",
            "historical_option_behavior_rows",
            "decision_rows",
            "rows",
            "items",
        ):
            value = payload.get(key)
            if isinstance(value, list):
                return [dict(item) for item in value if isinstance(item, Mapping)]

    return []


def _record_dates(record: Mapping[str, Any]) -> list[str]:
    dates: list[str] = []
    for key in (
        "decision_date",
        "date",
        "source_date",
        "as_of_date",
        "asof_date",
        "snapshot_date",
    ):
        value = _clean_text(record.get(key))
        if value and value not in dates:
            dates.append(value)
    return dates


def _record_symbol(record: Mapping[str, Any]) -> str:
    return _clean_text(record.get("symbol") or record.get("underlying") or record.get("ticker")).upper()


def _build_options_behavior_lookup(records: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    lookup: dict[tuple[str, str], dict[str, Any]] = {}

    for record in records:
        symbol = _record_symbol(record)
        if not symbol:
            continue

        for date_value in _record_dates(record):
            lookup[(symbol, date_value)] = dict(record)

    return lookup


def _lookup_options_behavior_override(
    lookup: Mapping[tuple[str, str], Mapping[str, Any]] | None,
    *,
    row: Mapping[str, Any],
    symbol: str,
) -> dict[str, Any]:
    if not lookup:
        return {}

    option_behavior = _as_mapping(row.get("option_behavior"))

    candidate_dates: list[str] = []
    for value in (
        row.get("decision_date"),
        row.get("date"),
        option_behavior.get("source_date"),
        option_behavior.get("date"),
        option_behavior.get("as_of_date"),
        row.get("source_date"),
    ):
        date_text = _clean_text(value)
        if date_text and date_text not in candidate_dates:
            candidate_dates.append(date_text)

    symbol_key = _clean_text(symbol).upper()

    for date_value in candidate_dates:
        found = lookup.get((symbol_key, date_value))
        if isinstance(found, Mapping):
            return dict(found)

    return {}


def _merge_options_behavior_items(
    base: Mapping[str, Any],
    override: Mapping[str, Any],
) -> dict[str, Any]:
    merged = dict(base)

    override_items: list[Mapping[str, Any]] = []

    nested_option_behavior = override.get("option_behavior")
    if isinstance(nested_option_behavior, Mapping):
        override_items.append(nested_option_behavior)

    override_items.append(override)

    for item in override_items:
        for key, value in item.items():
            if key == "option_behavior":
                continue

            if value in (None, ""):
                continue

            # Preserve the original decision-row IV/liquidity state. The richer source
            # may be a compatibility artifact and should not erase the coarse behavior state.
            if key == "state" and merged.get("state"):
                continue

            merged[key] = value

    return merged


def _parse_coarse_option_state(option_behavior_state: str) -> dict[str, str]:
    return _core_parse_coarse_option_state(option_behavior_state)


def _policy_options_behavior_state(option_behavior_state: str) -> str:
    return _core_policy_options_behavior_state(option_behavior_state)


def _premium_bias_from_option_state(option_behavior_state: str) -> str:
    return _core_premium_bias_from_option_state(option_behavior_state)


def _enriched_options_item(
    option_behavior: Mapping[str, Any],
    *,
    row: Mapping[str, Any],
    symbol: str,
) -> dict[str, Any]:
    coarse_state = (
        option_behavior.get("options_behavior_state")
        or option_behavior.get("option_behavior_state")
        or option_behavior.get("state")
        or row.get("options_behavior_state")
        or row.get("option_behavior_state")
    )
    return _core_normalize_option_behavior_policy_item(
        option_behavior,
        symbol=symbol,
        source_date=_source_date(option_behavior, row),
        fallback_state=coarse_state,
    )


def _family_statuses_from_item(item: Mapping[str, Any]) -> dict[str, str]:
    value = item.get("strategy_family_statuses")
    if isinstance(value, Mapping):
        return {str(k): str(v) for k, v in value.items()}

    statuses: dict[str, str] = {}

    for family in _as_string_list(item.get("favored_strategy_families")):
        statuses[family] = "favored"

    for family in _as_string_list(item.get("allowed_strategy_families")):
        statuses.setdefault(family, "allowed")

    for family in _as_string_list(item.get("discouraged_strategy_families")):
        statuses[family] = "discouraged"

    for family in _as_string_list(item.get("blocked_strategy_families")):
        statuses[family] = "blocked"

    return statuses


def enrich_decision_row_with_strategy_family_eligibility(
    row: Mapping[str, Any],
    *,
    include_engine_artifacts: bool = False,
    options_behavior_lookup: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    enriched = dict(row)

    try:
        regime_source, asset_behavior_source, options_behavior_source = _single_row_sources(row, options_behavior_lookup=options_behavior_lookup)

        merged_option_behavior = _first_mapping(
            options_behavior_source,
            (
                "option_behavior",
                "options_behavior",
                "option_behavior_items",
                "options_behavior_items",
                "items",
                "rows",
            ),
        )
        if merged_option_behavior:
            output_option_behavior = dict(_as_mapping(enriched.get("option_behavior")))
            for key, value in merged_option_behavior.items():
                if value in (None, ""):
                    continue
                if key == "state" and output_option_behavior.get("state"):
                    continue
                output_option_behavior[key] = value
            enriched["option_behavior"] = output_option_behavior

        alignment_artifact = build_signalforge_regime_asset_options_alignment(
            regime_source=regime_source,
            asset_behavior_source=asset_behavior_source,
            options_behavior_source=options_behavior_source,
        )

        alignment_item = _first_mapping(
            alignment_artifact,
            (
                "regime_asset_options_alignment_items",
                "alignment_items",
                "items",
            ),
        )

        eligibility_artifact = build_signalforge_strategy_family_eligibility(alignment_artifact)

        eligibility_item = _first_mapping(
            eligibility_artifact,
            (
                "strategy_family_eligibility_items",
                "eligibility_items",
                "items",
            ),
        )

        family_statuses = _family_statuses_from_item(eligibility_item)

        enriched["regime_asset_options_alignment"] = alignment_item
        enriched["strategy_family_eligibility"] = eligibility_item
        enriched["favored_strategy_families"] = _as_string_list(
            eligibility_item.get("favored_strategy_families")
        )
        enriched["allowed_strategy_families"] = _as_string_list(
            eligibility_item.get("allowed_strategy_families")
        )
        enriched["discouraged_strategy_families"] = _as_string_list(
            eligibility_item.get("discouraged_strategy_families")
        )
        enriched["blocked_strategy_families"] = _as_string_list(
            eligibility_item.get("blocked_strategy_families")
        )
        enriched["review_required_strategy_families"] = _as_string_list(
            eligibility_item.get("review_required_strategy_families")
        )
        enriched["strategy_family_statuses"] = family_statuses
        enriched["strategy_family_matrix_metadata_items"] = list(
            eligibility_item.get("strategy_family_matrix_metadata_items") or []
        )
        enriched["matrix_metadata_strategy_family_summary"] = eligibility_item.get(
            "matrix_metadata_strategy_family_summary"
        )
        enriched["strategy_family_eligibility_handoff"] = eligibility_item.get(
            "strategy_family_eligibility_handoff"
        )

        enriched["strategy_family_eligibility_enrichment"] = {
            "artifact_type": "historical_strategy_family_eligibility_enrichment_item",
            "enrichment_state": "available",
            "symbol": _symbol(row),
            "alignment_item_available": bool(alignment_item),
            "eligibility_item_available": bool(eligibility_item),
            "strategy_family_status_count": len(family_statuses),
        }

        if include_engine_artifacts:
            enriched["regime_asset_options_alignment_artifact"] = alignment_artifact
            enriched["strategy_family_eligibility_artifact"] = eligibility_artifact

        return enriched

    except Exception as exc:
        enriched["strategy_family_eligibility_enrichment"] = {
            "artifact_type": "historical_strategy_family_eligibility_enrichment_item",
            "enrichment_state": "error",
            "symbol": _symbol(row),
            "error_type": type(exc).__name__,
            "error_message": str(exc),
        }
        enriched.setdefault("strategy_family_statuses", {})
        return enriched


def build_historical_strategy_family_eligibility_enrichment(
    *,
    decision_rows: Sequence[Mapping[str, Any]],
    include_engine_artifacts: bool = False,
    options_behavior_records: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from collections import Counter

    options_behavior_lookup = _build_options_behavior_lookup(options_behavior_records or [])

    output_rows: list[dict[str, Any]] = []
    enrichment_state_counts: Counter[str] = Counter()
    strategy_family_status_counts: Counter[str] = Counter()

    rows_with_strategy_family_statuses = 0

    for row in decision_rows:
        enriched = enrich_decision_row_with_strategy_family_eligibility(
            row,
            include_engine_artifacts=include_engine_artifacts,
            options_behavior_lookup=options_behavior_lookup,
        )

        output_rows.append(enriched)

        enrichment = enriched.get("strategy_family_eligibility_enrichment")
        if isinstance(enrichment, Mapping):
            enrichment_state = _clean_text(enrichment.get("enrichment_state")) or "unknown"
        else:
            enrichment_state = "unknown"

        enrichment_state_counts[enrichment_state] += 1

        statuses = enriched.get("strategy_family_statuses")
        if isinstance(statuses, Mapping) and statuses:
            rows_with_strategy_family_statuses += 1
            for status in statuses.values():
                status_text = _clean_text(status) or "unknown"
                strategy_family_status_counts[status_text] += 1

    input_count = len(decision_rows)
    output_count = len(output_rows)

    blockers: list[str] = []
    if input_count > 0 and output_count == 0:
        blockers.append("no_enriched_decision_rows_created")

    if input_count > 0 and rows_with_strategy_family_statuses == 0:
        blockers.append("no_rows_with_strategy_family_statuses")

    strategy_family_status_coverage = (
        rows_with_strategy_family_statuses / input_count
        if input_count
        else 0.0
    )

    summary: dict[str, Any] = {
        "adapter_type": "historical_strategy_family_eligibility_enrichment_builder",
        "artifact_type": "signalforge_historical_strategy_family_eligibility_enrichment",
        "contract": "historical_strategy_family_eligibility_enrichment",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_decision_row_count": input_count,
        "output_decision_row_count": output_count,
        "rows_with_strategy_family_statuses": rows_with_strategy_family_statuses,
        "strategy_family_status_coverage": strategy_family_status_coverage,
        "enrichment_state_counts": dict(sorted(enrichment_state_counts.items())),
        "strategy_family_status_counts": dict(sorted(strategy_family_status_counts.items())),
        "options_behavior_integration_record_count": len(options_behavior_records or []),
        "options_behavior_integration_lookup_key_count": len(options_behavior_lookup),
        "include_engine_artifacts": include_engine_artifacts,
    }

    return output_rows, summary

def build_historical_strategy_family_eligibility_enrichment_artifact(
    *,
    decision_rows_path: Path,
    output_dir: Path,
    include_engine_artifacts: bool = False,
    options_behavior_integration_source_path: Path | None = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)

    rows_path = (
        output_dir
        / "signalforge_historical_strategy_family_eligibility_enriched_decision_rows.jsonl"
    )
    summary_path = (
        output_dir
        / "signalforge_historical_strategy_family_eligibility_enrichment_summary.json"
    )

    decision_rows = read_jsonl(decision_rows_path)
    options_behavior_records = (
        _load_json_or_jsonl_records(options_behavior_integration_source_path)
        if options_behavior_integration_source_path
        else []
    )

    output_rows, summary = build_historical_strategy_family_eligibility_enrichment(
        decision_rows=decision_rows,
        include_engine_artifacts=include_engine_artifacts,
        options_behavior_records=options_behavior_records,
    )

    summary["paths"] = {
        "decision_rows_path": str(decision_rows_path),
        "options_behavior_integration_source_path": (
            str(options_behavior_integration_source_path)
            if options_behavior_integration_source_path
            else None
        ),
        "rows_path": str(rows_path),
        "summary_path": str(summary_path),
    }

    with rows_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in output_rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")

    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)

    return summary
