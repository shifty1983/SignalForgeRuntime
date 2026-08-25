from __future__ import annotations

"""Forward-safe daily SignalForge core-decision orchestrator.

The workflow owns ordering, input validation, artifact writing, and readiness
rollup only. Trading decisions remain in the regime/behavior/alignment,
strategy-selection, portfolio-construction, execution-context, and execution-
translation core engines.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
import json

import yaml

from signalforge.engines.alignment.regime_asset_options_alignment import (
    build_signalforge_regime_asset_options_alignment,
)
from signalforge.engines.behavior.historical_decision_rows_core import (
    build_historical_decision_rows,
)
from signalforge.engines.execution.translation_rulebook import (
    CURRENT_DECISION_MODE as EXECUTION_CURRENT_DECISION_MODE,
    build_portfolio_execution_translation_rulebook,
)
from signalforge.engines.options_behavior.option_behavior_state import (
    CURRENT_DECISION_MODE as OPTION_BEHAVIOR_CURRENT_DECISION_MODE,
    build_signalforge_option_behavior_state,
)
from signalforge.engines.portfolio_construction.account_state import (
    build_account_state_contract,
    validate_account_state_payload,
)
from signalforge.engines.portfolio_construction.position_sizing import (
    CURRENT_DECISION_MODE as POSITION_SIZING_CURRENT_DECISION_MODE,
    build_portfolio_position_sizing_replay,
)
from signalforge.engines.portfolio_construction.selected_trade_sequence import (
    CURRENT_DECISION_MODE as SEQUENCE_CURRENT_DECISION_MODE,
    build_portfolio_selected_trade_sequence,
)
from signalforge.engines.strategy_selection.expectancy import (
    build_walk_forward_expectancy_rows,
)
from signalforge.engines.strategy_selection.grouped_ranked_selection import (
    CURRENT_DECISION_MODE as SELECTION_CURRENT_DECISION_MODE,
    build_grouped_ranked_strategy_selection,
)
from signalforge.engines.strategy_selection.leg_selection import (
    build_historical_strategy_leg_selection_rows,
)
from signalforge.engines.strategy_selection.strategy_candidate_rows import (
    build_historical_strategy_candidate_rows,
    load_strategy_policy,
)
from signalforge.engines.strategy_selection.canonical_concrete_strategy_eligibility_dual_path import (
    build_signalforge_strategy_family_eligibility,
)
from signalforge.options_execution.current_execution_context import (
    build_current_execution_context,
)


SCHEMA_VERSION = "signalforge_daily_core_decision.v2"
DEFAULT_CONFIG_PATH = Path("config/daily_core_decision_v2.json")
DEFAULT_ARTIFACT_ROOT = Path("artifacts/daily_core_decision")
LATEST_POINTER_NAME = "latest_run.json"

REQUIRED_INPUT_ROLES = (
    "regime_source",
    "asset_behavior_source",
    "option_contract_features",
    "expectancy_training_rows",
    "account_state",
    "universe_config",
    "base_strategy_map",
)
OPTIONAL_INPUT_ROLES = (
    "market_price_rows",
    "strategy_policy",
)

DATE_KEYS = (
    "decision_date",
    "quote_date",
    "as_of_date",
    "source_date",
    "snapshot_date",
    "regime_date",
    "weekly_overlay_date",
    "date",
    "timestamp",
)
SYMBOL_KEYS = (
    "underlying_symbol",
    "underlying",
    "symbol",
    "ticker",
    "market_symbol",
)

ROLE_DISCOVERY_TOKENS: dict[str, tuple[tuple[str, int], ...]] = {
    "regime_source": (
        ("fred_weekly_regime_pipeline", 120),
        ("fred_regime_pipeline", 100),
        ("historical_regime_date_map", 80),
        ("regime", 20),
    ),
    "asset_behavior_source": (
        ("asset_behavior_decision_export", 120),
        ("asset_behavior", 60),
        ("market_price_behavior", 40),
    ),
    "expectancy_training_rows": (
        ("selected_strategy_outcome", 140),
        ("strategy_quote_outcome", 100),
        ("walk_forward_expectancy", 50),
        ("leg_selection", 20),
    ),
    "account_state": (("account_state", 120),),
    "market_price_rows": (
        ("market_price", 100),
        ("prices", 40),
        ("ohlc", 30),
    ),
    "strategy_policy": (("strategy_policy", 120),),
}


@dataclass(frozen=True)
class PreparedDailyCoreRun:
    report: dict[str, Any]
    manifest: dict[str, Any]
    run_dir: Path


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _write_json(path: str | Path, payload: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(dict(payload), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: str | Path, rows: Iterable[Mapping[str, Any]]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), sort_keys=True, default=str) + "\n")


def _read_json(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def _read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at {path}:{line_number}: {exc}") from exc
            if isinstance(value, dict):
                rows.append(value)
    return rows


def _load_records(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix in {".jsonl", ".ndjson"}:
        return _read_jsonl(source)
    if suffix == ".json":
        value = json.loads(source.read_text(encoding="utf-8-sig"))
        if isinstance(value, list):
            return [dict(row) for row in value if isinstance(row, Mapping)]
        if isinstance(value, Mapping):
            for key in (
                "rows",
                "items",
                "data",
                "records",
                "asset_behaviors",
                "asset_behavior_items",
                "asset_behavior_decision_items",
                "decision_export_items",
                "option_behavior_items",
                "options_behavior_items",
                "date_map_items",
                "weekly_regime_rows",
                "regime_rows",
            ):
                rows = value.get(key)
                if isinstance(rows, list):
                    return [dict(row) for row in rows if isinstance(row, Mapping)]
            return [dict(value)]
        return []
    if suffix == ".parquet":
        try:
            import polars as pl
        except ImportError as exc:
            raise RuntimeError("polars is required to read parquet daily-core inputs") from exc
        return [dict(row) for row in pl.read_parquet(source).to_dicts()]
    raise ValueError(f"Unsupported input format: {source}")


def _load_config(path: str | Path) -> dict[str, Any]:
    value = _read_json(path)
    if value.get("schema_version") not in {
        "signalforge_daily_core_config.v2",
        None,
    }:
        raise ValueError(f"Unsupported daily-core config schema: {value.get('schema_version')}")
    return value


def _parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _date_text(value: Any) -> str | None:
    parsed = _parse_date(value)
    return parsed.isoformat() if parsed else None


def _first(mapping: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value not in (None, ""):
            return value
    return None


def _symbol(row: Mapping[str, Any]) -> str | None:
    value = _first(row, SYMBOL_KEYS)
    text = str(value or "").strip().upper()
    return text or None


def _row_date(row: Mapping[str, Any]) -> str | None:
    return _date_text(_first(row, DATE_KEYS))


def _source_date(payload: Mapping[str, Any]) -> str | None:
    return _date_text(_first(payload, DATE_KEYS))


def _path_score(role: str, path: Path) -> int:
    lower = path.as_posix().lower()
    score = 0
    for token, weight in ROLE_DISCOVERY_TOKENS.get(role, ()):
        if token in lower:
            score += weight
    if any(token in path.name.lower() for token in ("summary", "manifest", "qc", "audit")):
        score -= 80
    if role in {"expectancy_training_rows", "market_price_rows"} and path.suffix.lower() in {
        ".jsonl",
        ".parquet",
    }:
        score += 20
    return score


def _discover_role(role: str, roots: Sequence[Path]) -> tuple[str | None, list[dict[str, Any]]]:
    candidates: list[dict[str, Any]] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".json", ".jsonl", ".parquet"}:
                continue
            score = _path_score(role, path)
            if score <= 0:
                continue
            candidates.append(
                {
                    "path": str(path),
                    "score": score,
                    "size_bytes": path.stat().st_size,
                }
            )
    candidates.sort(key=lambda row: (-int(row["score"]), str(row["path"]).lower()))
    if not candidates:
        return None, []
    best_score = int(candidates[0]["score"])
    best = [row for row in candidates if int(row["score"]) == best_score]
    if len(best) != 1:
        return None, candidates[:15]
    return str(best[0]["path"]), candidates[:15]


def _resolve_inputs(
    *,
    config: Mapping[str, Any],
    overrides: Mapping[str, str | None],
) -> tuple[dict[str, str | None], dict[str, list[dict[str, Any]]]]:
    configured = config.get("input_paths")
    if not isinstance(configured, Mapping):
        configured = {}

    discovery_roots = [
        Path(str(value))
        for value in config.get(
            "discovery_roots",
            ["data/canonical/signalforge_pipeline", "artifacts"],
        )
    ]

    resolved: dict[str, str | None] = {}
    discovery: dict[str, list[dict[str, Any]]] = {}
    for role in REQUIRED_INPUT_ROLES + OPTIONAL_INPUT_ROLES:
        value = overrides.get(role) or configured.get(role)
        if value:
            resolved[role] = str(value)
            discovery[role] = [{"path": str(value), "score": "explicit_or_configured"}]
            continue

        # Optional inputs must remain unset unless explicitly configured.
        # Broad artifact discovery can otherwise select smoke-test or
        # diagnostic files that are not production decision inputs.
        if role in OPTIONAL_INPUT_ROLES:
            resolved[role] = None
            discovery[role] = []
            continue

        discovered, candidates = _discover_role(role, discovery_roots)
        resolved[role] = discovered
        discovery[role] = candidates

    return resolved, discovery


def _configured_symbols(universe_path: str | Path) -> tuple[list[str], dict[str, list[str]]]:
    value = yaml.safe_load(Path(universe_path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, Mapping):
        raise ValueError("Universe config must contain a mapping")
    ingestion_groups = value.get("ingestion_universes")
    universes = value.get("universes")
    if not isinstance(ingestion_groups, list):
        raise ValueError("ingestion_universes must be a list")
    if not isinstance(universes, Mapping):
        raise ValueError("universes must be a mapping")

    groups_by_symbol: defaultdict[str, list[str]] = defaultdict(list)
    for raw_group in ingestion_groups:
        group = str(raw_group or "").strip()
        group_payload = universes.get(group)
        if not isinstance(group_payload, Mapping):
            raise ValueError(f"Universe group {group!r} must be a mapping")
        raw_symbols = group_payload.get("symbols")
        if not isinstance(raw_symbols, list):
            raise ValueError(f"Universe group {group!r} must contain a symbols list")
        for raw_symbol in raw_symbols:
            symbol = str(raw_symbol or "").strip().upper()
            if symbol:
                groups_by_symbol[symbol].append(group)
    return sorted(groups_by_symbol), {
        symbol: sorted(set(groups)) for symbol, groups in sorted(groups_by_symbol.items())
    }


def _exact_date_records(
    path: str | Path,
    decision_date: str,
) -> list[dict[str, Any]]:
    source = Path(path)
    if source.suffix.lower() not in {".jsonl", ".ndjson"}:
        return [row for row in _load_records(source) if _row_date(row) == decision_date]

    rows: list[dict[str, Any]] = []
    with source.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                row = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at {source}:{line_number}: {exc}") from exc
            if isinstance(row, dict) and _row_date(row) == decision_date:
                rows.append(row)
    return rows


def _artifact_items_for_exact_date(
    path: str | Path,
    decision_date: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    source = Path(path)
    payload: dict[str, Any] = {}
    if source.suffix.lower() == ".json":
        raw = json.loads(source.read_text(encoding="utf-8-sig"))
        if isinstance(raw, Mapping):
            payload = dict(raw)

    rows = _load_records(source)
    top_date = _source_date(payload)
    exact: list[dict[str, Any]] = []
    undated: list[dict[str, Any]] = []
    observed_dates: set[str] = set()

    for row in rows:
        row_date = _row_date(row)
        if row_date:
            observed_dates.add(row_date)
            if row_date == decision_date:
                exact.append(dict(row))
        else:
            undated.append(dict(row))

    used_artifact_date = False
    if not exact and top_date == decision_date and undated:
        exact = undated
        used_artifact_date = True

    report = {
        "path": str(source),
        "artifact_date": top_date,
        "observed_dates": sorted(observed_dates),
        "exact_date_row_count": len(exact),
        "used_artifact_date_for_undated_items": used_artifact_date,
    }
    return payload, exact, report


def _regime_snapshot(
    path: str | Path,
    decision_date: str,
    max_age_days: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    source = _read_json(path)
    rows: list[dict[str, Any]] = []
    for key in (
        "date_map_items",
        "weekly_regime_rows",
        "regime_rows",
        "rows",
        "items",
    ):
        value = source.get(key)
        if isinstance(value, list):
            rows = [dict(row) for row in value if isinstance(row, Mapping)]
            if rows:
                break

    if not rows:
        rows = [source]

    target = date.fromisoformat(decision_date)
    eligible = [
        row
        for row in rows
        if (parsed := _parse_date(_first(row, DATE_KEYS))) is not None and parsed <= target
    ]
    chosen = max(eligible, key=lambda row: _parse_date(_first(row, DATE_KEYS)) or date.min) if eligible else None
    if chosen is None and _source_date(source):
        source_dt = date.fromisoformat(_source_date(source) or decision_date)
        if source_dt <= target:
            chosen = source
    if chosen is None:
        return {}, {
            "is_ready": False,
            "blockers": ["no_regime_row_on_or_before_decision_date"],
        }

    chosen_date = _date_text(_first(chosen, DATE_KEYS)) or _source_date(source)
    age_days = (target - date.fromisoformat(chosen_date)).days if chosen_date else None
    blockers: list[str] = []
    if age_days is None:
        blockers.append("regime_source_date_missing")
    elif age_days > max_age_days:
        blockers.append("regime_source_too_stale")

    nested = chosen.get("latest_weekly_overlay_row")
    if not isinstance(nested, Mapping):
        nested = chosen.get("regime_row")
    if not isinstance(nested, Mapping):
        nested = chosen

    snapshot = {
        **source,
        **dict(chosen),
        "latest_weekly_overlay_row": dict(nested),
        "as_of_date": chosen_date,
        "decision_date": decision_date,
        "requires_manual_approval": True,
    }
    report = {
        "is_ready": not blockers,
        "blockers": blockers,
        "decision_date": decision_date,
        "selected_regime_date": chosen_date,
        "age_days": age_days,
        "max_age_days": max_age_days,
    }
    return snapshot, report


def _option_index(rows: Sequence[Mapping[str, Any]], decision_date: str) -> dict[tuple[str, str], list[dict[str, Any]]]:
    index: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for raw in rows:
        row = dict(raw)
        symbol = _symbol(row)
        if symbol and _row_date(row) == decision_date:
            index[(symbol, decision_date)].append(row)
    return dict(index)


def _market_rows_from_contracts(
    rows: Sequence[Mapping[str, Any]],
    decision_date: str,
) -> list[dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}
    for row in rows:
        symbol = _symbol(row)
        if not symbol or symbol in output:
            continue
        price = _first(
            row,
            (
                "underlying_price",
                "underlying_close",
                "underlying_mark",
                "close",
                "price",
            ),
        )
        if price not in (None, ""):
            output[symbol] = {
                "symbol": symbol,
                "date": decision_date,
                "close": price,
            }
    return [output[symbol] for symbol in sorted(output)]


def _asset_state(item: Mapping[str, Any]) -> str | None:
    value = _first(
        item,
        (
            "asset_behavior_state",
            "behavior_state",
            "final_decision",
            "directional_stance",
            "state",
        ),
    )
    return str(value) if value not in (None, "") else None


def _option_state(item: Mapping[str, Any]) -> str | None:
    value = _first(
        item,
        (
            "option_behavior_state",
            "behavior_state",
            "coarse_options_behavior_state",
            "state",
        ),
    )
    return str(value) if value not in (None, "") else None


def _regime_state(snapshot: Mapping[str, Any]) -> str | None:
    value = _first(
        snapshot,
        (
            "macro_regime_label",
            "policy_regime_label",
            "macro_regime",
            "regime_state",
            "regime_label",
        ),
    )
    if value not in (None, ""):
        return str(value)
    nested = snapshot.get("latest_weekly_overlay_row")
    if isinstance(nested, Mapping):
        value = _first(nested, ("regime_state", "regime_label", "macro_regime"))
        return str(value) if value not in (None, "") else None
    return None


def _coverage_artifact(
    *,
    decision_date: str,
    configured_symbols: Sequence[str],
    groups_by_symbol: Mapping[str, Sequence[str]],
    option_symbols: set[str],
    asset_symbols: set[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    configured = set(configured_symbols)
    unavailable = sorted(configured - option_symbols)
    option_not_configured = sorted(option_symbols - configured)
    option_missing_asset = sorted(option_symbols - asset_symbols)

    skips = [
        {
            "artifact_type": "signalforge_daily_option_availability_skip",
            "decision_date": decision_date,
            "symbol": symbol,
            "universe_groups": list(groups_by_symbol.get(symbol, [])),
            "eligibility_state": "option_data_unavailable",
            "skip_reason": "no_exact_date_option_contract_features",
            "requires_manual_approval": True,
            "trade_authorization": "not_authorized_by_option_availability_gate",
        }
        for symbol in unavailable
    ]

    blockers: list[str] = []
    warnings: list[str] = []
    if not option_symbols:
        blockers.append("no_exact_date_option_symbols")
    if option_missing_asset:
        blockers.append("exact_date_option_symbols_missing_asset_behavior")
    if option_not_configured:
        warnings.append("option_symbols_not_in_configured_universe")

    artifact = {
        "artifact_type": "signalforge_daily_option_availability_gate",
        "schema_version": "signalforge_daily_option_availability_gate.v1",
        "decision_date": decision_date,
        "is_ready": not blockers,
        "decision_state": "partial_ready" if option_symbols and unavailable and not blockers else "ready" if not blockers else "blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "configured_underlying_symbol_count": len(configured),
        "exact_date_option_symbol_count": len(option_symbols & configured),
        "option_unavailable_symbol_count": len(unavailable),
        "active_decision_symbol_count": len(option_symbols & asset_symbols & configured),
        "option_symbols_not_in_configured_universe": option_not_configured,
        "option_symbols_missing_asset_behavior": option_missing_asset,
        "option_coverage_fraction": (
            len(option_symbols & configured) / len(configured) if configured else None
        ),
        "requires_manual_approval": True,
        "trade_authorization": "not_authorized_by_option_availability_gate",
    }
    return artifact, skips


def _stage_blockers(
    prefix: str,
    summary: Mapping[str, Any],
    *,
    nonfatal: set[str] | None = None,
) -> list[str]:
    """Normalize blocker shapes without treating policy review as a system block."""

    allowed = {str(value) for value in (nonfatal or set())}
    reasons: list[str] = []

    for key in ("blockers", "blocked_reasons"):
        values = summary.get(key)
        if isinstance(values, Sequence) and not isinstance(
            values,
            (str, bytes, bytearray),
        ):
            reasons.extend(str(value) for value in values if value not in (None, ""))

    blocker_items = summary.get("blocker_items")
    if isinstance(blocker_items, Sequence) and not isinstance(
        blocker_items,
        (str, bytes, bytearray),
    ):
        for item in blocker_items:
            if isinstance(item, Mapping):
                reason = item.get("reason") or item.get("blocked_reason")
                if reason not in (None, ""):
                    reasons.append(str(reason))
            elif item not in (None, ""):
                reasons.append(str(item))

    # Alignment and family eligibility legitimately use needs_review as a
    # policy handoff. Only an explicit blocked state is a workflow blocker.
    status = str(summary.get("status") or "").strip().lower()
    decision_state = str(summary.get("decision_state") or "").strip().lower()
    readiness_state = str(summary.get("readiness_state") or "").strip().lower()
    explicitly_blocked = (
        status == "blocked"
        or decision_state == "blocked"
        or decision_state.endswith("_blocked")
        or readiness_state.endswith("_blocked")
    )
    blocker_count = int(summary.get("blocker_count") or 0)
    if (explicitly_blocked or blocker_count > 0) and not reasons:
        reasons.append("stage_reported_blocked_without_reason")

    return [
        f"{prefix}:{reason}"
        for reason in sorted(set(reasons))
        if reason not in allowed
    ]


def _paper_review_package(
    *,
    decision_date: str,
    translation_rows: Sequence[Mapping[str, Any]],
    output_dir: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    state_counts: Counter[str] = Counter()

    for raw in translation_rows:
        row = dict(raw)
        translation_state = str(row.get("translation_state") or "unknown")
        if translation_state == "current_execution_translation_ready":
            review_state = "paper_review_candidate"
        elif translation_state == "paper_review_required":
            review_state = "paper_review_required"
        elif translation_state in {"valid_no_trade", "skipped"}:
            review_state = "skip"
        else:
            review_state = "blocked"
        state_counts[review_state] += 1
        rows.append(
            {
                **row,
                "paper_review_state": review_state,
                "requires_manual_approval": True,
                "paper_execution_supported": review_state
                in {"paper_review_candidate", "paper_review_required"},
                "live_execution_supported": False,
                "order_submission_allowed": False,
                "trade_authorization": "not_authorized_by_daily_core_workflow",
                "order_intent": None,
                "broker_order_id": None,
            }
        )

    rows_path = output_dir / "signalforge_daily_paper_review_rows.jsonl"
    summary_path = output_dir / "signalforge_daily_paper_review_summary.json"
    _write_jsonl(rows_path, rows)

    candidate_count = state_counts["paper_review_candidate"] + state_counts["paper_review_required"]
    summary = {
        "artifact_type": "signalforge_daily_paper_review_package",
        "schema_version": "signalforge_daily_paper_review_package.v2",
        "contract": "daily_paper_review_package",
        "decision_date": decision_date,
        "is_ready": state_counts["blocked"] == 0,
        "paper_review_candidate_count": candidate_count,
        "ready_translation_candidate_count": state_counts["paper_review_candidate"],
        "manual_rule_review_candidate_count": state_counts["paper_review_required"],
        "skip_count": state_counts["skip"],
        "blocked_count": state_counts["blocked"],
        "paper_review_state_counts": dict(sorted(state_counts.items())),
        "requires_manual_approval": True,
        "paper_execution_supported": candidate_count > 0,
        "live_execution_supported": False,
        "order_submission_allowed": False,
        "trade_authorization": "not_authorized_by_daily_core_workflow",
        "paper_order_created": False,
        "live_order_created": False,
        "maintenance_and_defense_state": "not_automated",
        "paths": {
            "rows_path": str(rows_path),
            "summary_path": str(summary_path),
        },
    }
    _write_json(summary_path, summary)
    return rows, summary


def prepare_daily_core_run(
    *,
    decision_date: str,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    input_overrides: Mapping[str, str | None] | None = None,
) -> PreparedDailyCoreRun:
    parsed_date = _parse_date(decision_date)
    if parsed_date is None:
        raise ValueError("decision_date must be YYYY-MM-DD")
    decision_date = parsed_date.isoformat()

    config = _load_config(config_path)
    resolved, discovery = _resolve_inputs(
        config=config,
        overrides=dict(input_overrides or {}),
    )

    blockers: list[str] = []
    warnings: list[str] = []
    for role in REQUIRED_INPUT_ROLES:
        path_text = resolved.get(role)
        if not path_text:
            blockers.append(f"unresolved_required_input:{role}")
        elif not Path(path_text).is_file():
            blockers.append(f"required_input_missing:{role}:{path_text}")

    for role in OPTIONAL_INPUT_ROLES:
        path_text = resolved.get(role)
        if path_text and not Path(path_text).is_file():
            warnings.append(f"optional_input_missing:{role}:{path_text}")
            resolved[role] = None

    account_validation: dict[str, Any] | None = None
    if resolved.get("account_state") and Path(str(resolved["account_state"])).is_file():
        result = validate_account_state_payload(_read_json(str(resolved["account_state"])))
        account_validation = result.summary
        if not result.summary.get("is_ready"):
            blockers.extend(
                f"account_state:{reason}"
                for reason in result.summary.get("blockers", [])
            )

    configured_symbol_count: int | None = None
    if resolved.get("universe_config") and Path(str(resolved["universe_config"])).is_file():
        try:
            configured_symbols, _groups = _configured_symbols(str(resolved["universe_config"]))
            configured_symbol_count = len(configured_symbols)
        except Exception as exc:
            blockers.append(f"universe_config_invalid:{type(exc).__name__}:{exc}")

    artifact_root = Path(str(config.get("artifact_root") or DEFAULT_ARTIFACT_ROOT))
    run_id = f"{decision_date.replace('-', '')}_{_utc_now().strftime('%Y%m%dT%H%M%SZ')}"
    run_dir = artifact_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "artifact_type": "signalforge_daily_core_input_manifest",
        "schema_version": "signalforge_daily_core_input_manifest.v2",
        "run_id": run_id,
        "decision_date": decision_date,
        "config_path": str(config_path),
        "input_paths": resolved,
        "configured_underlying_symbol_count": configured_symbol_count,
        "created_at_utc": _utc_now().isoformat(),
        "requires_manual_approval": True,
    }
    report = {
        "artifact_type": "signalforge_daily_core_prepare_report",
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "decision_date": decision_date,
        "is_ready": not blockers,
        "readiness_state": "daily_core_ready_to_run" if not blockers else "daily_core_prepare_blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "resolved_input_paths": resolved,
        "input_discovery_candidates": discovery,
        "account_state_validation": account_validation,
        "configured_underlying_symbol_count": configured_symbol_count,
        "requires_manual_approval": True,
        "paper_execution_supported": False,
        "live_execution_supported": False,
        "trade_authorization": "not_authorized_by_daily_core_prepare",
    }

    manifest_path = run_dir / "signalforge_daily_core_resolved_input_manifest.json"
    report_path = run_dir / "signalforge_daily_core_prepare_report.json"
    _write_json(manifest_path, manifest)
    _write_json(report_path, report)
    _write_json(
        artifact_root / LATEST_POINTER_NAME,
        {
            "run_id": run_id,
            "state": "prepared" if report["is_ready"] else "prepare_blocked",
            "run_dir": str(run_dir),
            "manifest": str(manifest_path),
            "prepare_report": str(report_path),
            "closure": None,
        },
    )
    return PreparedDailyCoreRun(report=report, manifest=manifest, run_dir=run_dir)


def run_daily_core_decision(
    *,
    decision_date: str,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    input_overrides: Mapping[str, str | None] | None = None,
) -> dict[str, Any]:
    prepared = prepare_daily_core_run(
        decision_date=decision_date,
        config_path=config_path,
        input_overrides=input_overrides,
    )
    if not prepared.report.get("is_ready"):
        return prepared.report

    config = _load_config(config_path)
    paths = prepared.manifest["input_paths"]
    decision_date = str(prepared.manifest["decision_date"])
    run_dir = prepared.run_dir
    stages = run_dir / "stages"
    blockers: list[str] = []
    warnings: list[str] = []
    stage_summaries: dict[str, Any] = {}

    configured_symbols, groups_by_symbol = _configured_symbols(paths["universe_config"])

    execution_cfg = config.get("execution_context") if isinstance(config.get("execution_context"), Mapping) else {}
    execution_context = build_current_execution_context(
        contract_features_path=Path(paths["option_contract_features"]),
        base_strategy_map_path=Path(paths["base_strategy_map"]),
        decision_date=decision_date,
        output_dir=stages / "01_execution_context",
        lookback_calendar_days=int(execution_cfg.get("lookback_calendar_days", 180)),
        rolling_window=int(execution_cfg.get("rolling_window", 60)),
    )
    execution_summary = execution_context.summary
    stage_summaries["execution_context"] = execution_summary
    blockers.extend(_stage_blockers("execution_context", execution_summary))

    exact_contract_path_text = execution_summary.get("paths", {}).get("exact_contract_features_path")
    exact_contract_rows = (
        _read_jsonl(exact_contract_path_text)
        if exact_contract_path_text and Path(exact_contract_path_text).is_file()
        else []
    )

    option_behavior = build_signalforge_option_behavior_state(
        exact_contract_rows,
        mode=OPTION_BEHAVIOR_CURRENT_DECISION_MODE,
        decision_date=decision_date,
    )
    option_stage_dir = stages / "02_option_behavior"
    option_rows_path = option_stage_dir / "signalforge_current_option_behavior_rows.jsonl"
    option_summary_path = option_stage_dir / "signalforge_current_option_behavior_summary.json"
    option_artifact_path = option_stage_dir / "signalforge_current_option_behavior.json"
    _write_jsonl(option_rows_path, option_behavior.get("option_behavior_items", []))
    option_summary = {
        key: value
        for key, value in option_behavior.items()
        if key not in {"option_behavior_items", "options_behavior_items"}
    }
    option_summary["paths"] = {
        "rows_path": str(option_rows_path),
        "summary_path": str(option_summary_path),
        "artifact_path": str(option_artifact_path),
    }
    _write_json(option_artifact_path, option_behavior)
    _write_json(option_summary_path, option_summary)
    stage_summaries["option_behavior"] = option_summary
    blockers.extend(_stage_blockers("option_behavior", option_summary))

    regime_cfg = config.get("regime") if isinstance(config.get("regime"), Mapping) else {}
    regime_snapshot, regime_report = _regime_snapshot(
        paths["regime_source"],
        decision_date,
        max_age_days=int(regime_cfg.get("max_age_days", 14)),
    )
    regime_dir = stages / "03_regime"
    _write_json(regime_dir / "signalforge_current_regime_snapshot.json", regime_snapshot)
    _write_json(regime_dir / "signalforge_current_regime_snapshot_summary.json", regime_report)
    stage_summaries["regime"] = regime_report
    blockers.extend(_stage_blockers("regime", regime_report))

    asset_payload, asset_items, asset_report = _artifact_items_for_exact_date(
        paths["asset_behavior_source"],
        decision_date,
    )
    asset_symbols = {symbol for row in asset_items if (symbol := _symbol(row))}
    if not asset_items:
        asset_report.update({"is_ready": False, "blockers": ["no_exact_date_asset_behavior_rows"]})
    else:
        asset_report.update({"is_ready": True, "blockers": []})
    asset_report["exact_date_symbol_count"] = len(asset_symbols)
    asset_dir = stages / "04_asset_behavior"
    _write_jsonl(asset_dir / "signalforge_current_asset_behavior_rows.jsonl", asset_items)
    _write_json(asset_dir / "signalforge_current_asset_behavior_summary.json", asset_report)
    stage_summaries["asset_behavior"] = asset_report
    blockers.extend(_stage_blockers("asset_behavior", asset_report))

    option_items = [dict(row) for row in option_behavior.get("option_behavior_items", [])]
    option_symbols = {symbol for row in option_items if (symbol := _symbol(row))}
    coverage, skip_rows = _coverage_artifact(
        decision_date=decision_date,
        configured_symbols=configured_symbols,
        groups_by_symbol=groups_by_symbol,
        option_symbols=option_symbols,
        asset_symbols=asset_symbols,
    )
    coverage_dir = stages / "05_option_availability"
    coverage_path = coverage_dir / "signalforge_daily_option_availability_gate.json"
    skip_path = coverage_dir / "signalforge_daily_option_availability_skips.jsonl"
    coverage["paths"] = {
        "gate_path": str(coverage_path),
        "skip_rows_path": str(skip_path),
    }
    _write_json(coverage_path, coverage)
    _write_jsonl(skip_path, skip_rows)
    stage_summaries["option_availability"] = coverage
    blockers.extend(_stage_blockers("option_availability", coverage))
    warnings.extend(f"option_availability:{value}" for value in coverage.get("warnings", []))

    active_symbols = sorted(set(configured_symbols) & option_symbols & asset_symbols)
    asset_by_symbol = {
        symbol: dict(row)
        for row in asset_items
        if (symbol := _symbol(row)) in active_symbols
    }
    option_by_symbol = {
        symbol: dict(row)
        for row in option_items
        if (symbol := _symbol(row)) in active_symbols
    }

    asset_current = {
        "artifact_type": asset_payload.get("artifact_type") or "signalforge_current_asset_behavior_source",
        "status": asset_payload.get("status") or "ready",
        "is_ready": True,
        "asset_behaviors": [asset_by_symbol[symbol] for symbol in active_symbols],
        "asset_behavior_items": [asset_by_symbol[symbol] for symbol in active_symbols],
    }
    option_current = {
        **option_behavior,
        "option_behavior_items": [option_by_symbol[symbol] for symbol in active_symbols],
        "options_behavior_items": [option_by_symbol[symbol] for symbol in active_symbols],
    }

    # SIGNALFORGE_STATE_ADAPTER_AUTHORITATIVE_V138_BEGIN
    from signalforge.decision_architecture.adapters.state import AlignmentStateAdapter as _SFAlignmentStateAdapterV138
    alignment = _SFAlignmentStateAdapterV138().build_alignment_artifact_from_sources(
        regime_source=regime_snapshot,
        asset_behavior_source=asset_current,
        options_behavior_source=option_current,
    )
    # SIGNALFORGE_STATE_ADAPTER_AUTHORITATIVE_V138_END
    alignment_path = stages / "06_alignment" / "signalforge_regime_asset_options_alignment.json"
    _write_json(alignment_path, alignment)
    stage_summaries["alignment"] = alignment
    blockers.extend(_stage_blockers("alignment", alignment))

    family = build_signalforge_strategy_family_eligibility(alignment)
    family_path = stages / "07_family_eligibility" / "signalforge_strategy_family_eligibility.json"
    _write_json(family_path, family)
    stage_summaries["strategy_family_eligibility"] = family
    blockers.extend(_stage_blockers("strategy_family_eligibility", family))

    contract_market_rows = _market_rows_from_contracts(exact_contract_rows, decision_date)
    explicit_market_rows = (
        _exact_date_records(paths["market_price_rows"], decision_date)
        if paths.get("market_price_rows")
        else []
    )
    market_by_symbol = {
        symbol: dict(row)
        for row in [*contract_market_rows, *explicit_market_rows]
        if (symbol := _symbol(row))
    }

    regime_value = _regime_state(regime_snapshot)
    regime_date = regime_report.get("selected_regime_date") or decision_date
    regime_rows = [{"date": regime_date, "regime_state": regime_value}]
    asset_norm = [
        {
            **asset_by_symbol[symbol],
            "symbol": symbol,
            "date": decision_date,
            "asset_behavior_state": _asset_state(asset_by_symbol[symbol]),
        }
        for symbol in active_symbols
    ]
    option_norm = [
        {
            **option_by_symbol[symbol],
            "symbol": symbol,
            "date": decision_date,
            "option_behavior_state": _option_state(option_by_symbol[symbol]),
        }
        for symbol in active_symbols
    ]
    inventory_gate = {
        "artifact_type": "signalforge_daily_core_inventory_gate",
        "contract": "daily_core_current_inventory_gate",
        "is_ready": bool(active_symbols),
        "market_symbols": active_symbols,
        "option_underlyings": active_symbols,
        "accepted_missing_option_behavior_symbols": [],
        "accepted_missing_contract_outcome_symbols": [],
        "context_only_symbols": [],
    }
    decision_artifact = build_historical_decision_rows(
        inventory_gate=inventory_gate,
        regime_rows=regime_rows,
        asset_behavior_rows=asset_norm,
        option_behavior_rows=option_norm,
        start_date=decision_date,
        end_date=decision_date,
        market_price_rows=[market_by_symbol[symbol] for symbol in active_symbols if symbol in market_by_symbol],
        symbol_overrides=active_symbols,
    )
    decision_rows = [dict(row) for row in decision_artifact.get("decision_rows", [])]

    alignment_by_symbol = {
        symbol: dict(row)
        for row in alignment.get("alignment_items", [])
        if isinstance(row, Mapping) and (symbol := _symbol(row))
    }
    family_items = family.get("strategy_family_eligibility_items") or []
    family_by_symbol = {
        symbol: dict(row)
        for row in family_items
        if isinstance(row, Mapping) and (symbol := _symbol(row))
    }
    for row in decision_rows:
        symbol = str(row.get("symbol") or "").upper()
        row["regime"] = {**regime_snapshot, **dict(row.get("regime") or {})}
        row["asset_behavior"] = {**asset_by_symbol.get(symbol, {}), **dict(row.get("asset_behavior") or {})}
        row["option_behavior"] = {**option_by_symbol.get(symbol, {}), **dict(row.get("option_behavior") or {})}
        row["regime_asset_options_alignment"] = alignment_by_symbol.get(symbol, {})
        row["strategy_family_eligibility"] = family_by_symbol.get(symbol, {})
        row["strategy_family_statuses"] = dict(
            family_by_symbol.get(symbol, {}).get("strategy_family_statuses") or {}
        )

    decision_dir = stages / "08_decision_rows"
    decision_rows_path = decision_dir / "signalforge_current_decision_rows.jsonl"
    decision_summary_path = decision_dir / "signalforge_current_decision_rows_summary.json"
    decision_summary = {
        **{key: value for key, value in decision_artifact.items() if key != "decision_rows"},
        "artifact_type": "signalforge_current_decision_rows",
        "contract": "current_decision_rows",
        "decision_mode": "current_decision",
    }
    _write_jsonl(decision_rows_path, decision_rows)
    _write_json(decision_summary_path, decision_summary)
    stage_summaries["decision_rows"] = decision_summary
    blockers.extend(_stage_blockers("decision_rows", decision_summary))
    if len(decision_rows) != len(active_symbols):
        blockers.append(
            f"decision_rows:active_symbol_count_mismatch:expected={len(active_symbols)}:actual={len(decision_rows)}"
        )

    strategy_policy = load_strategy_policy(paths.get("strategy_policy"))
    candidate_rows, candidate_summary = build_historical_strategy_candidate_rows(
        decision_rows=decision_rows,
        strategy_policy=strategy_policy,
        emit_blocked_rows=False,
    )
    candidate_summary = {
        **candidate_summary,
        "artifact_type": "signalforge_current_strategy_candidate_rows",
        "contract": "current_strategy_candidate_rows",
        "decision_mode": "current_decision",
    }
    candidate_dir = stages / "09_candidates"
    _write_jsonl(candidate_dir / "signalforge_current_strategy_candidate_rows.jsonl", candidate_rows)
    _write_json(candidate_dir / "signalforge_current_strategy_candidate_rows_summary.json", candidate_summary)
    stage_summaries["candidates"] = candidate_summary
    blockers.extend(
        _stage_blockers(
            "candidates",
            candidate_summary,
            nonfatal={
                "no_strategy_candidate_rows_created",
                "no_available_strategy_candidate_rows_created",
            },
        )
    )

    leg_cfg = config.get("leg_selection") if isinstance(config.get("leg_selection"), Mapping) else {}
    leg_rows, leg_summary = build_historical_strategy_leg_selection_rows(
        candidate_rows=candidate_rows,
        option_index=_option_index(exact_contract_rows, decision_date),
        max_spread_pct=float(leg_cfg.get("max_spread_pct", 0.50)),
        exit_buffer_days=int(leg_cfg.get("exit_buffer_days", 1)),
        emit_blocked_rows=False,
    )
    leg_summary = {
        **leg_summary,
        "artifact_type": "signalforge_current_strategy_leg_selection_rows",
        "contract": "current_strategy_leg_selection_rows",
        "decision_mode": "current_decision",
    }
    leg_dir = stages / "10_leg_selection"
    _write_jsonl(leg_dir / "signalforge_current_strategy_leg_selection_rows.jsonl", leg_rows)
    _write_json(leg_dir / "signalforge_current_strategy_leg_selection_rows_summary.json", leg_summary)
    stage_summaries["leg_selection"] = leg_summary
    blockers.extend(
        _stage_blockers(
            "leg_selection",
            leg_summary,
            nonfatal={"no_leg_selection_rows_written", "no_selected_leg_rows"},
        )
    )

    selection_cfg = config.get("selection") if isinstance(config.get("selection"), Mapping) else {}
    minimum_sample_count = int(selection_cfg.get("minimum_sample_count", 20))
    training_rows = _load_records(paths["expectancy_training_rows"])
    current_expectancy_rows: list[dict[str, Any]] = []
    expectancy_summary: dict[str, Any]
    if leg_rows:
        all_expectancy_rows, raw_expectancy_summary = build_walk_forward_expectancy_rows(
            [*training_rows, *leg_rows],
            minimum_sample_count=minimum_sample_count,
        )
        current_ids = {
            str(row.get("leg_selection_id") or row.get("strategy_candidate_id") or "")
            for row in leg_rows
        }
        current_expectancy_rows = [
            dict(row)
            for row in all_expectancy_rows
            if _row_date(row) == decision_date
            and str(row.get("leg_selection_id") or row.get("strategy_candidate_id") or "") in current_ids
        ]
        expectancy_summary = {
            **raw_expectancy_summary,
            "artifact_type": "signalforge_current_expectancy",
            "contract": "current_expectancy",
            "decision_mode": "current_decision",
            "historical_training_row_count": len(training_rows),
            "current_candidate_row_count": len(leg_rows),
            "current_expectancy_row_count": len(current_expectancy_rows),
        }
        fatal_expectancy = {
            "output_row_count_does_not_match_input_row_count",
            "rows_missing_decision_date",
            "rows_using_current_row_outcome",
            "rows_using_future_rows",
            "rows_missing_training_window_end",
            "rows_missing_strategy",
        }
        blockers.extend(
            _stage_blockers(
                "expectancy",
                expectancy_summary,
                nonfatal=set(expectancy_summary.get("blockers", [])) - fatal_expectancy,
            )
        )
        if len(current_expectancy_rows) != len(leg_rows):
            blockers.append(
                f"expectancy:current_row_count_mismatch:expected={len(leg_rows)}:actual={len(current_expectancy_rows)}"
            )
    else:
        expectancy_summary = {
            "artifact_type": "signalforge_current_expectancy",
            "contract": "current_expectancy",
            "decision_mode": "current_decision",
            "decision_state": "valid_no_trade",
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "historical_training_row_count": len(training_rows),
            "current_candidate_row_count": 0,
            "current_expectancy_row_count": 0,
        }

    expectancy_dir = stages / "11_expectancy"
    _write_jsonl(expectancy_dir / "signalforge_current_expectancy_rows.jsonl", current_expectancy_rows)
    _write_json(expectancy_dir / "signalforge_current_expectancy_summary.json", expectancy_summary)
    stage_summaries["expectancy"] = expectancy_summary

    selection_rows, selection_summary = build_grouped_ranked_strategy_selection(
        expectancy_rows=current_expectancy_rows,
        decision_groups=decision_rows,
        minimum_sample_count=minimum_sample_count,
        allowed_construction_qualities=tuple(
            str(value)
            for value in selection_cfg.get("allowed_construction_qualities", [])
            if value not in (None, "")
        ),
        mode=SELECTION_CURRENT_DECISION_MODE,
    )
    selection_dir = stages / "12_selection"
    selection_rows_path = selection_dir / "signalforge_current_strategy_selection_rows.jsonl"
    selection_summary_path = selection_dir / "signalforge_current_strategy_selection_rows_summary.json"
    selection_summary["paths"] = {
        "rows_path": str(selection_rows_path),
        "summary_path": str(selection_summary_path),
    }
    _write_jsonl(selection_rows_path, selection_rows)
    _write_json(selection_summary_path, selection_summary)
    stage_summaries["selection"] = selection_summary
    blockers.extend(_stage_blockers("selection", selection_summary))

    # SIGNALFORGE_VARIANT_F_SHADOW_SIDECAR_BEGIN
    from signalforge.workflows.variant_f_shadow_sidecar import (
        emit_variant_f_shadow_sidecar as _emit_variant_f_shadow_sidecar,
    )
    _emit_variant_f_shadow_sidecar(selection_rows=selection_rows)
    # SIGNALFORGE_VARIANT_F_SHADOW_SIDECAR_END

    sequence_result = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=selection_rows,
        strategy_selection_summary=selection_summary,
        output_dir=stages / "13_selected_trade_sequence",
        mode=SEQUENCE_CURRENT_DECISION_MODE,
    )
    stage_summaries["selected_trade_sequence"] = sequence_result.summary
    blockers.extend(_stage_blockers("selected_trade_sequence", sequence_result.summary))

    account_result = build_account_state_contract(
        payload=_read_json(paths["account_state"]),
        output_dir=stages / "14_account_state",
    )
    stage_summaries["account_state"] = account_result.summary
    blockers.extend(_stage_blockers("account_state", account_result.summary))

    sizing_cfg = config.get("position_sizing") if isinstance(config.get("position_sizing"), Mapping) else {}
    sizing_result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=sequence_result.rows,
        selected_trade_sequence_summary=sequence_result.summary,
        output_dir=stages / "15_position_sizing",
        mode=POSITION_SIZING_CURRENT_DECISION_MODE,
        account_state=account_result.account_state,
        risk_per_trade_pct=float(sizing_cfg.get("risk_per_trade_pct", 0.01)),
        max_trade_risk_dollars=float(sizing_cfg.get("max_trade_risk_dollars", 1000.0)),
        max_portfolio_heat_pct=float(sizing_cfg.get("max_portfolio_heat_pct", 0.10)),
        max_new_positions=int(sizing_cfg.get("max_new_positions", 10)),
        symbol_risk_cap_dollars=(
            float(sizing_cfg["symbol_risk_cap_dollars"])
            if sizing_cfg.get("symbol_risk_cap_dollars") not in (None, "")
            else None
        ),
    )
    stage_summaries["position_sizing"] = sizing_result.summary
    blockers.extend(_stage_blockers("position_sizing", sizing_result.summary))

    resolved_rules_path = execution_summary.get("paths", {}).get("resolved_execution_rules_path")
    resolved_rules = (
        _read_jsonl(resolved_rules_path)
        if resolved_rules_path and Path(resolved_rules_path).is_file()
        else []
    )
    translation_result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=sizing_result.rows,
        position_sizing_summary=sizing_result.summary,
        resolved_execution_rule_rows=resolved_rules,
        base_strategy_map=_read_json(paths["base_strategy_map"]),
        output_dir=stages / "16_execution_translation",
        mode=EXECUTION_CURRENT_DECISION_MODE,
        execution_capacity_policy=config.get("execution_capacity_policy"),
    )
    stage_summaries["execution_translation"] = translation_result.summary
    blockers.extend(_stage_blockers("execution_translation", translation_result.summary))

    paper_rows, paper_summary = _paper_review_package(
        decision_date=decision_date,
        translation_rows=translation_result.rows,
        output_dir=stages / "17_paper_review",
    )
    stage_summaries["paper_review"] = paper_summary
    if not paper_summary.get("is_ready"):
        blockers.append("paper_review:blocked_translation_rows")

    blockers = sorted(set(blockers))
    warnings = sorted(set(warnings))
    paper_candidate_count = int(paper_summary.get("paper_review_candidate_count") or 0)
    if blockers:
        daily_decision_state = "blocked"
    elif paper_candidate_count:
        daily_decision_state = "paper_review_candidates_available"
    else:
        daily_decision_state = "valid_no_trade"

    closure = {
        "artifact_type": "signalforge_daily_core_decision_closure",
        "schema_version": SCHEMA_VERSION,
        "run_id": prepared.manifest["run_id"],
        "decision_date": decision_date,
        "completed_at_utc": _utc_now().isoformat(),
        "is_ready": not blockers,
        "readiness_state": (
            "daily_core_decision_blocked"
            if blockers
            else (
                "daily_core_decision_ready_for_manual_paper_review"
                if daily_decision_state == "paper_review_candidates_available"
                else "daily_core_decision_ready_valid_no_trade"
            )
        ),
        "daily_decision_state": daily_decision_state,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "coverage": {
            "configured_underlying_symbol_count": coverage.get("configured_underlying_symbol_count"),
            "exact_date_option_symbol_count": coverage.get("exact_date_option_symbol_count"),
            "option_unavailable_symbol_count": coverage.get("option_unavailable_symbol_count"),
            "active_decision_symbol_count": coverage.get("active_decision_symbol_count"),
            "option_coverage_state": coverage.get("decision_state"),
        },
        "stage_counts": {
            "configured_underlying_symbols": len(configured_symbols),
            "exact_date_option_symbols": len(option_symbols),
            "active_decision_symbols": len(active_symbols),
            "option_unavailable_skips": len(skip_rows),
            "alignment_items": len(alignment.get("alignment_items") or []),
            "family_eligibility_items": len(family_items),
            "decision_rows": len(decision_rows),
            "candidate_rows": len(candidate_rows),
            "leg_selection_rows": len(leg_rows),
            "current_expectancy_rows": len(current_expectancy_rows),
            "selection_rows": len(selection_rows),
            "selected_trade_sequence_rows": len(sequence_result.rows),
            "sized_trade_rows": sizing_result.summary.get("sized_trade_count"),
            "translated_rows": len(translation_result.rows),
            "paper_review_candidates": paper_candidate_count,
        },
        "stage_summaries": stage_summaries,
        "paths": {
            "resolved_input_manifest": str(run_dir / "signalforge_daily_core_resolved_input_manifest.json"),
            "prepare_report": str(run_dir / "signalforge_daily_core_prepare_report.json"),
            "option_availability_gate": str(coverage_path),
            "option_availability_skips": str(skip_path),
            "selection_rows": str(selection_rows_path),
            "selection_summary": str(selection_summary_path),
            "selected_trade_sequence_rows": sequence_result.summary.get("paths", {}).get("rows_path"),
            "selected_trade_sequence_summary": sequence_result.summary.get("paths", {}).get("summary_path"),
            "position_sizing_rows": sizing_result.summary.get("paths", {}).get("rows_path"),
            "position_sizing_summary": sizing_result.summary.get("paths", {}).get("summary_path"),
            "execution_translation_rows": translation_result.summary.get("paths", {}).get("rows_path"),
            "execution_translation_summary": translation_result.summary.get("paths", {}).get("summary_path"),
            "paper_review_rows": paper_summary.get("paths", {}).get("rows_path"),
            "paper_review_summary": paper_summary.get("paths", {}).get("summary_path"),
        },
        "canonical_mutation_performed": False,
        "requires_manual_approval": True,
        "paper_execution_supported": not blockers,
        "live_execution_supported": False,
        "order_submission_allowed": False,
        "trade_authorization": "not_authorized_by_daily_core_workflow",
        "paper_order_created": False,
        "live_order_created": False,
        "maintenance_and_defense_state": "not_automated",
        "explicit_exclusions": [
            "automatic_order_creation",
            "automatic_entry_submission",
            "automatic_exit_submission",
            "automatic_maintenance_actions",
            "automatic_defense_actions",
            "live_broker_routing",
        ],
    }
    closure_path = run_dir / "signalforge_daily_core_decision_closure.json"
    _write_json(closure_path, closure)

    artifact_root = Path(str(config.get("artifact_root") or DEFAULT_ARTIFACT_ROOT))
    _write_json(
        artifact_root / LATEST_POINTER_NAME,
        {
            "run_id": prepared.manifest["run_id"],
            "state": "ready" if closure["is_ready"] else "blocked",
            "daily_decision_state": daily_decision_state,
            "run_dir": str(run_dir),
            "manifest": str(run_dir / "signalforge_daily_core_resolved_input_manifest.json"),
            "prepare_report": str(run_dir / "signalforge_daily_core_prepare_report.json"),
            "closure": str(closure_path),
        },
    )
    return closure


def daily_core_status(config_path: str | Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    config = _load_config(config_path)
    artifact_root = Path(str(config.get("artifact_root") or DEFAULT_ARTIFACT_ROOT))
    pointer_path = artifact_root / LATEST_POINTER_NAME
    if not pointer_path.is_file():
        return {
            "artifact_type": "signalforge_daily_core_status",
            "is_ready": False,
            "state": "no_daily_core_run",
            "latest_pointer": str(pointer_path),
        }
    pointer = _read_json(pointer_path)
    result = {
        "artifact_type": "signalforge_daily_core_status",
        "is_ready": pointer.get("state") == "ready",
        "state": pointer.get("state"),
        "daily_decision_state": pointer.get("daily_decision_state"),
        "run_id": pointer.get("run_id"),
        "latest_pointer": str(pointer_path),
        "run_dir": pointer.get("run_dir"),
        "manifest": pointer.get("manifest"),
        "prepare_report": pointer.get("prepare_report"),
        "closure": pointer.get("closure"),
    }
    closure_path = pointer.get("closure")
    if closure_path and Path(str(closure_path)).is_file():
        closure = _read_json(str(closure_path))
        result.update(
            {
                "decision_date": closure.get("decision_date"),
                "closure_is_ready": closure.get("is_ready"),
                "closure_readiness_state": closure.get("readiness_state"),
                "blocker_count": closure.get("blocker_count"),
                "coverage": closure.get("coverage"),
                "stage_counts": closure.get("stage_counts"),
                "paper_review_rows": closure.get("paths", {}).get("paper_review_rows"),
            }
        )
    return result
